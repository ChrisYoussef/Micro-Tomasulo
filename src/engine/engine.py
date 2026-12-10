"""The cycle-by-cycle Tomasulo engine.

One ``step()`` is one clock cycle. Stage order is fixed: writeback, execute,
memory, branch, issue, fetch, stats. The engine owns all architectural state and
hands the outside world an immutable ``Snapshot``; nothing reads engine internals.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace

from src.branch import BRANCH_OPCODES, BranchUnit, RecoveryManager, TwoBitPredictor
from src.branch.memory_ordering import issue_clash, make_memory_gate
from src.branch.predictor import INSTRUCTION_BYTES
from src.execute.alu import CompletedResult, ExecutionUnit
from src.frontend import FetchQueue
from src.issue.issue_stage import Instruction, IssueStage, RegisterFile, ReservationStation
from src.memory.data_cache import DataCache
from src.memory.load_store_buffers import OPCODE_TO_DATA_TYPE, MemoryUnit
from src.memory.memory import Memory
from src.writeback import Candidate, arbitrate, grabbers, write_register

from .config import Config
from .snapshot import Snapshot
from .stats import StatsCollector

CYCLE_LIMIT = 100_000
# Instructions fetched ahead of issue. Issue takes at most one per cycle, so any
# size >= 1 gives the same timing; 4 shows a few upcoming instructions in the GUI.
FETCH_QUEUE_SIZE = 4
LOAD_OPCODES = frozenset({"LW", "LD", "L.D"})
STORE_OPCODES = frozenset({"SW", "SD", "S.D"})
MEMORY_OPCODES = LOAD_OPCODES | STORE_OPCODES


class TomasuloEngine:
    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()
        self._initialize()

    def load_program(self, instructions: Sequence[Instruction]) -> None:
        if isinstance(instructions, (str, bytes)):
            raise TypeError("Pass parsed Instructions; parsing is the frontend's job")
        program = [_numbered(instruction, index) for index, instruction in enumerate(instructions)]
        self._initialize()
        self._start(program)

    def reset(self) -> None:
        program = self.program
        self._initialize()
        self._start(program)

    def _start(self, program: list[Instruction]) -> None:
        self.program = program
        self.fetch_queue = FetchQueue(program, capacity=FETCH_QUEUE_SIZE)
        # Cycle 0 prefetch, so the first instruction can issue in cycle 1.
        self.fetch_queue.fill(cycle=0)
        self.halted = not program

    @property
    def pc(self) -> int:
        """Index of the next instruction to issue (the queue head, else the fetch PC)."""
        head = self.fetch_queue.peek()
        byte_pc = head.pc if head is not None else self.fetch_queue.pc
        return byte_pc // INSTRUCTION_BYTES

    def step(self) -> Snapshot:
        self._advance()
        return self.snapshot()

    def _advance(self) -> None:
        """One clock cycle, without building a snapshot (run() uses it directly)."""
        if self.halted:
            return

        self.cycle += 1
        self.broadcast = None
        # el 2 sets dol bto3 el cycle di bas (timing rule: el CDB bya5od cycle):
        # _woken = sequences 5adet value men el CDB delwa2ty -> yebda2o execute el cycle el gaya
        # _freed = stations/buffers fadyet delwa2ty -> issue feeha el cycle el gaya
        self._woken = set()
        self._freed = set()

        try:
            self._writeback_stage()
            self._execute_stage()
            self._memory_stage()
            self._branch_stage()
            issued = self._issue_stage()
            self._fetch_stage(issued)
        except Exception as exc:  # noqa: BLE001
            # el program 3amal 7aga mamnoo3a (address barra el memory, DIV.D 3ala 0, ...):
            # nwa2af el simulation b message badal ma el GUI ye2a3
            self._fail(f"Cycle {self.cycle}: {exc}")
            return
        self.stats.tick()

        if self.fetch_queue.done and not self._any_station_busy():
            self.halted = True

    def run(self) -> Snapshot:
        # men gheir snapshot kol cycle: el snapshot feeh kol el rows, fa law 3amalnah kol
        # cycle el run el tawil bey2a bati2 gedan
        while not self.halted:
            self._advance()
            if self.cycle > CYCLE_LIMIT:
                self._fail(f"Cycle limit {CYCLE_LIMIT} reached near pc {self.pc}")
                break
        return self.snapshot()

    def snapshot(self) -> Snapshot:
        return Snapshot(
            cycle=self.cycle,
            pc=self.pc,
            halted=self.halted,
            note=self.note,
            queue=tuple(
                {"index": index, "pc": instruction.pc, "text": _format(instruction)}
                for index, instruction in enumerate(self.program)
            ),
            stations=tuple(_station_view(station) for station in self.issue_stage.stations),
            load_buffer=tuple(self.memory_unit.snapshot()["load_buffers"]),
            store_buffer=tuple(self.memory_unit.snapshot()["store_buffers"]),
            registers={
                "F": dict(self.fp_registers.values),
                "R": dict(self.int_registers.values),
                "status": {**self.fp_registers.status, **self.int_registers.status},
            },
            cache=self.cache.snapshot(),
            predictor=self.predictor.snapshot(),
            stats=self.stats.to_dict(),
            memory=tuple(self.memory.snapshot()),
            mode="in-order" if self.config.in_order else "tomasulo",
            broadcast=self.broadcast,
            fetch_queue=tuple(
                {**entry, "text": _format(self.fetch_queue.memory.instruction_at(entry["pc"]))}
                for entry in self.fetch_queue.snapshot()
            ),
            flushed=self.fetch_queue.flushed,
            issue_wait=self.issue_wait,
        )

    def _initialize(self) -> None:
        self.fp_registers = RegisterFile.create(
            [f"F{i}" for i in range(self.config.fp_registers)],
            self.config.fp_initial_values,
        )
        self.int_registers = RegisterFile.create(
            [f"R{i}" for i in range(self.config.int_registers)],
            self.config.int_initial_values,
        )
        self.issue_stage = IssueStage(
            self.fp_registers, self.int_registers, self.config.station_counts()
        )
        self.execution = ExecutionUnit(self.config.execution_latencies())
        self.predictor = TwoBitPredictor()
        # Branches share the integer reservation stations with ADDI/SUBI.
        self.branch_unit = BranchUnit(
            self.int_registers,
            [station for station in self.issue_stage.stations if station.unit == "int"],
            self.config.branch_latency(),
        )
        self.recovery = RecoveryManager(self.fp_registers, self.int_registers)
        self.memory = Memory(size=self.config.memory_size, fill=self.config.memory_fill)
        self.cache = DataCache(
            self.memory,
            self.config.cache_size,
            self.config.block_size,
            self.config.cache_hit_latency,
            self.config.cache_miss_penalty,
        )
        self.memory_unit = MemoryUnit(
            self.cache,
            max(1, self.config.load_buffers()),
            max(1, self.config.store_buffers()),
            self.config.memory_ports,
        )
        self._memory_gate = make_memory_gate(self.recovery)
        self._redirect: int | None = None  # byte PC a predicted-taken branch jumps to
        self.stats = StatsCollector()
        self.program: list[Instruction] = []
        self.fetch_queue = FetchQueue([], capacity=FETCH_QUEUE_SIZE)
        self.cycle = 0
        self.halted = True
        self.note = ""
        self.issue_wait = ""  # why the queue head did not issue this cycle (shown in the GUI)
        self.broadcast: dict[str, object] | None = None
        self._pending: dict[str, CompletedResult] = {}
        self._issue_order: dict[str, int] = {}
        self._sequence_tag: dict[int, str] = {}
        self._tag_pc: dict[str, int] = {}
        self._sequence_pc: dict[int, int] = {}
        self._load_dest: dict[str, str] = {}
        self._exec_started: set[str] = set()
        self._next_sequence = 0
        self._woken: set[int] = set()
        self._freed: set[str] = set()

    def _writeback_stage(self) -> None:
        """Publish one result per cycle on the CDB (see src/writeback/).

        ALU results and finished loads all compete for the ONE bus; the oldest
        issue sequence wins and the others wait for the next cycle.
        """
        candidates = [
            Candidate(
                self._issue_order.get(tag, 0),
                tag,
                result.value,
                result.destination or "",
                result.instruction.pc,
            )
            for tag, result in self._pending.items()
        ]
        for sequence, tag, value in self.memory_unit.get_ready_loads():
            candidates.append(
                Candidate(
                    sequence,
                    tag,
                    value,
                    self._load_dest.get(tag, ""),
                    self._tag_pc.get(tag, 0),
                    is_load=True,
                )
            )
        winner, losers = arbitrate(candidates)
        if winner is None:
            return
        if losers:
            self.stats.record_cdb_conflict()
        tag, value = winner.tag, winner.value

        # Timing rule: men byosta5dem el value di yebda2 el cycle el gaya, mesh delwa2ty.
        # Lazem net3arraf 3aleihom ABL el broadcast (ba3do el tag1/tag2 bytemsa7o).
        self._woken = grabbers(
            tag,
            self.issue_stage.stations,
            self._issue_order,
            (*self.memory_unit.load_buffers, *self.memory_unit.store_buffers),
        )
        # el station/buffer elly katab fadi delwa2ty, bas el reuse el cycle el gaya
        self._freed = {tag}

        if winner.is_load:
            self.memory_unit.complete_load(tag)
            self._wake(tag, value)
        else:
            self.issue_stage.receive_broadcast(tag, value)
        write_register(winner.destination, tag, value, self.fp_registers, self.int_registers)
        self.memory_unit.snoop_cdb(tag, value)
        # A wrong-path rename can make write_if_current skip this value, so the
        # checkpoint needs it too or a flush would restore a stale register.
        self.recovery.on_broadcast(tag, value)
        self.stats.record_writeback(winner.pc, self.cycle, winner.sequence)
        self.broadcast = {
            "tag": tag,
            "destination": winner.destination,
            "value": value,
            "grabbed_by": sorted(self._woken),
            # el 5asraneen: 5elso bas mestanyeen dorhom 3al CDB
            "waiting": [loser.tag for loser in losers],
        }
        self._forget(tag)

    def _wake(self, tag: str, value: object) -> None:
        for station in self.issue_stage.stations:
            if station.busy:
                station.capture(tag, value)

    def _forget(self, tag: str) -> None:
        self._issue_order.pop(tag, None)
        self._tag_pc.pop(tag, None)
        self._load_dest.pop(tag, None)
        self._exec_started.discard(tag)

    def _execute_stage(self) -> None:
        # Instructions behind an unresolved branch wait in their stations.
        runnable = [
            station
            for station in self.issue_stage.stations
            if not (
                station.busy
                and self.recovery.is_speculative(self._issue_order.get(station.name, -1))
            )
            # law lessa wa5ed el operand men el CDB el cycle di, yestanna cycle
            and self._issue_order.get(station.name, -1) not in self._woken
        ]
        # Kol station lewa7dha 3ashan kol opcode leeh latency (MUL.D 10, DIV.D 40):
        # el ALU bey2ra el latency bel unit bas, fa ne7ot latency el opcode fel unit
        # abl ma n3mel step lel station di (men gheir ma ne8ayar file el ALU)
        results = []
        for station in runnable:
            if station.busy and station.instruction is not None:
                latency = self.config.latency_of(station.instruction.opcode, station.unit)
                if latency is not None:
                    self.execution.latencies[station.unit] = latency
            results.extend(self.execution.step([station]))
        self._pending = {result.tag: result for result in results}
        for station in self.issue_stage.stations:
            if station.busy and station.executing and station.name not in self._exec_started:
                self._exec_started.add(station.name)
                self.stats.record_exec_start(
                    station.instruction.pc, self.cycle, self._issue_order.get(station.name)
                )
        for result in results:
            self.stats.record_exec_end(
                result.instruction.pc, self.cycle, self._issue_order.get(result.tag)
            )

    def _memory_stage(self) -> None:
        """Advance the load/store buffers; address clashes decide who may start."""
        events = self.memory_unit.step_execute(self.cycle, self._may_access_memory)
        for inst_id in events["started"]:
            self.stats.record_exec_start(self._sequence_pc.get(inst_id, 0), self.cycle, inst_id)
        for inst_id in events["finished_loads"]:
            self.stats.record_exec_end(self._sequence_pc.get(inst_id, 0), self.cycle, inst_id)
        for inst_id in events["finished_stores"]:
            pc = self._sequence_pc.get(inst_id, 0)
            self.stats.record_exec_end(pc, self.cycle, inst_id)
            self.stats.record_writeback(pc, self.cycle, inst_id)
            tag = self._sequence_tag.pop(inst_id, None)
            if tag is not None:
                self._forget(tag)
                # el store buffer fadi delwa2ty, bas el reuse el cycle el gaya
                self._freed.add(tag)

    def _may_access_memory(self, entry, load_buffers, store_buffers) -> bool:
        # law lessa wa5ed el base aw el value men el CDB el cycle di, yestanna cycle
        if entry.inst_id in self._woken:
            return False
        return self._memory_gate(entry, load_buffers, store_buffers)

    def _branch_stage(self) -> None:
        """Execute branches, train the predictor, and confirm or flush.

        Only the oldest unresolved branch may execute, so a flush always removes
        every younger branch with it. A mispredict redirects the fetch queue here, before
        issue, so the correct path starts issuing this same cycle.
        """
        outcomes = self.branch_unit.step(
            # el branch bardo: law R register lessa gai men el CDB el cycle di, yestanna cycle
            lambda sequence: not self.recovery.is_speculative(sequence)
            and sequence not in self._woken
        )
        for station in self.branch_unit.active_stations():
            if station.executing and station.name not in self._exec_started:
                self._exec_started.add(station.name)
                self.stats.record_exec_start(
                    station.instruction.pc, self.cycle, self._issue_order.get(station.name)
                )
        for outcome in outcomes:
            pc = outcome.instruction.pc
            self._issue_order.pop(outcome.tag, None)
            self._exec_started.discard(outcome.tag)
            self.stats.record_exec_start(pc, self.cycle, outcome.sequence)
            self.stats.record_exec_end(pc, self.cycle, outcome.sequence)
            # el branch malhash CDB: 5elset hena (bte2ra fel IPC)
            self.stats.record_resolved(pc, outcome.sequence)
            # el INT station fadyet delwa2ty, bas el reuse el cycle el gaya
            self._freed.add(outcome.tag)
            self.predictor.update(outcome.taken)
            if not outcome.mispredicted:
                self.recovery.confirm(outcome.sequence)
                continue
            self.stats.record_mispredict()
            self._mark_flushed_memory(outcome.sequence)
            self.recovery.flush(outcome.sequence, self._flush_entries(), self.memory_unit)
            # Drop everything fetched down the wrong path and fetch the right one now,
            # so the correct-path instruction can still issue this cycle.
            self.fetch_queue.redirect(outcome.next_pc)
            self.fetch_queue.fill(self.cycle)
            break

    def _flush_entries(self) -> list[tuple[int, str, object]]:
        return [
            (
                self._issue_order[station.name],
                station.name,
                lambda station=station: self._squash(station),
            )
            for station in self.issue_stage.stations
            if station.busy and station.name in self._issue_order
        ]

    def _mark_flushed_memory(self, branch_sequence: int) -> None:
        # el loads/stores elly gat ba3d el branch hatetshal (recovery -> flush_after):
        # ne3lem el rows "flushed" w nenseehom abl ma yetshalo
        for entry in (*self.memory_unit.load_buffers, *self.memory_unit.store_buffers):
            if entry.busy and entry.inst_id > branch_sequence:
                self.stats.record_flush(entry.inst_id)
                self._sequence_tag.pop(entry.inst_id, None)
                self._forget(entry.tag)

    def _squash(self, station: ReservationStation) -> None:
        sequence = self._issue_order.get(station.name)
        if sequence is not None:
            # el row yefdal fel table bas ne3lem 3aleih "flushed"
            self.stats.record_flush(sequence)
        self._issue_order.pop(station.name, None)
        self._pending.pop(station.name, None)
        self._exec_started.discard(station.name)
        if self.branch_unit.holds_branch(station):
            self.branch_unit.clear(station)
        else:
            station.clear()

    def _issue_stage(self) -> bool:
        self._redirect = None
        self.issue_wait = ""
        instruction = self.fetch_queue.peek()
        if instruction is None:
            return False
        opcode = instruction.opcode.strip().upper()
        is_branch = opcode in BRANCH_OPCODES
        is_memory = opcode in MEMORY_OPCODES
        if not is_branch and not is_memory and opcode not in IssueStage.UNIT_FOR_OPCODE:
            self._fail(f"{opcode} at pc {instruction.pc} is not supported by the issue stage")
            return False
        if self.config.in_order and self._any_station_busy():
            self.stats.record_stall()
            return False
        # el seats elly etfaddet el cycle di ma7gooza le7add el cycle el gaya
        with self._holding_freed():
            if is_memory:
                return self._issue_memory(instruction, opcode)
            if is_branch:
                return self._issue_branch(instruction, opcode)
            return self._issue_alu(instruction)

    @contextmanager
    def _holding_freed(self) -> Iterator[None]:
        """Timing rule: a station/buffer freed this cycle is reused NEXT cycle.

        The issue code of the other modules picks any seat that is not busy, so
        while issue runs we mark this cycle's freed seats busy, then undo it.
        """
        held = [
            seat
            for seat in (
                *self.issue_stage.stations,
                *self.memory_unit.load_buffers,
                *self.memory_unit.store_buffers,
            )
            if not seat.busy and getattr(seat, "name", getattr(seat, "tag", None)) in self._freed
        ]
        for seat in held:
            seat.busy = True
        try:
            yield
        finally:
            for seat in held:
                seat.busy = False

    def _issue_alu(self, instruction: Instruction) -> bool:
        station = self.issue_stage.issue(instruction)
        if station is None:
            self.stats.record_stall()
            return False
        self.stats.record_issue(
            instruction.pc, self.cycle, _format(instruction), self._next_sequence
        )
        self._issue_order[station.name] = self._next_sequence
        self._tag_pc[station.name] = instruction.pc
        self._sequence_pc[self._next_sequence] = instruction.pc
        self._sequence_tag[self._next_sequence] = station.name
        self._next_sequence += 1
        return True

    def _issue_memory(self, instruction: Instruction, opcode: str) -> bool:
        """Issue a load or store into its buffer.

        Encoding: ``Instruction(opcode, destination, source1, immediate=offset)``
        where ``source1`` is the integer base register and, for a store,
        ``destination`` is the register holding the value.
        """
        is_load = opcode in LOAD_OPCODES
        base = instruction.source1
        offset = instruction.immediate
        if not isinstance(base, str) or not base.upper().startswith("R"):
            self._fail(f"{opcode} at pc {instruction.pc} needs an integer base register")
            return False
        if type(offset) is not int:
            self._fail(f"{opcode} at pc {instruction.pc} needs an integer offset")
            return False
        data = instruction.destination
        if not isinstance(data, str) or not data:
            what = "destination register" if is_load else "value register"
            self._fail(f"{opcode} at pc {instruction.pc} needs a {what}")
            return False
        limit = self.config.load_buffers() if is_load else self.config.store_buffers()
        if limit == 0:
            kind = "load" if is_load else "store"
            self._fail(f"{opcode} at pc {instruction.pc} needs {kind} buffers")
            return False

        data_registers = (
            self.fp_registers if data.upper().startswith("F") else self.int_registers
        )
        if data.upper() not in data_registers.values:
            self._fail(f"Unknown register {data!r} at pc {instruction.pc}")
            return False

        value_base, tag_base = self.int_registers.read(base)
        # Lecture 13 slides 32-34: el address unit bey7seb el address in program order,
        # w abl ma el load/store yd5ol el buffer nshoof el A field beta3 el buffers.
        # Law fe clash (aw el base lessa mesh gahez) mayt3amalosh issue w el issue ye2af.
        if tag_base is not None:
            self.issue_wait = f"{base.upper()} not ready (waiting for {tag_base})"
            self.stats.record_stall()
            return False
        address = int(value_base) + offset
        clash = issue_clash(
            is_load,
            address,
            OPCODE_TO_DATA_TYPE[opcode],
            self.memory_unit.load_buffers,
            self.memory_unit.store_buffers,
        )
        if clash is not None:
            self.issue_wait = f"address clash with {clash.tag} (address {address})"
            self.stats.record_stall()
            return False
        sequence = self._next_sequence
        if is_load:
            if not self.memory_unit.has_free_load():
                self.issue_wait = "no free load buffer"
                self.stats.record_stall()
                return False
            tag = self.memory_unit.issue_load(
                sequence, opcode, offset, value_base, tag_base
            )
            self._load_dest[tag] = data.upper()
            # renaming: el register da delwa2ty mestanny el load buffer (zay F0 <- Load1),
            # 3ashan ay instruction ba3daha (MUL.D F2, F0, F4) testanna el load mesh te2ra 2adim
            data_registers.rename(data, tag)
        else:
            if not self.memory_unit.has_free_store():
                self.issue_wait = "no free store buffer"
                self.stats.record_stall()
                return False
            value, tag_value = data_registers.read(data)
            tag = self.memory_unit.issue_store(
                sequence, opcode, offset, value_base, tag_base, value, tag_value
            )

        self.stats.record_issue(instruction.pc, self.cycle, _format(instruction), sequence)
        self._issue_order[tag] = sequence
        self._tag_pc[tag] = instruction.pc
        self._sequence_pc[sequence] = instruction.pc
        self._sequence_tag[sequence] = tag
        self._next_sequence += 1
        return True

    def _issue_branch(self, instruction: Instruction, opcode: str) -> bool:
        """Issue a branch and follow its prediction (see src/branch/recovery.py)."""
        if not self.branch_unit.stations or self.branch_unit.latency is None:
            self._fail(
                f"{opcode} at pc {instruction.pc} needs integer stations and a branch latency"
            )
            return False
        try:
            self.branch_unit.validate(instruction)
        except ValueError as exc:
            self._fail(f"{exc} (pc {instruction.pc})")
            return False
        target_index = instruction.immediate // INSTRUCTION_BYTES
        if target_index > len(self.program):
            self._fail(f"{opcode} at pc {instruction.pc} jumps outside the program")
            return False
        predicted_taken = self.predictor.predict()
        sequence = self._next_sequence
        station = self.branch_unit.issue(instruction, sequence, predicted_taken)
        if station is None:
            self.stats.record_stall()
            return False
        self.recovery.on_branch_issue(sequence)
        self.stats.record_issue(instruction.pc, self.cycle, _format(instruction), sequence)
        self._issue_order[station.name] = sequence
        self._tag_pc[station.name] = instruction.pc
        self._sequence_pc[sequence] = instruction.pc
        self._sequence_tag[sequence] = station.name
        self._next_sequence += 1
        if predicted_taken:
            self._redirect = instruction.immediate
        return True

    def _fetch_stage(self, issued: bool) -> None:
        """Retire the issued instruction from the queue, follow a predicted-taken
        branch (flushing what was fetched after it), then top the queue up."""
        if issued:
            self.fetch_queue.pop()
            if self._redirect is not None:
                self.fetch_queue.redirect(self._redirect)
        self.fetch_queue.fill(self.cycle)

    def _any_station_busy(self) -> bool:
        if any(station.busy for station in self.issue_stage.stations):
            return True
        return any(
            entry.busy
            for entry in (*self.memory_unit.load_buffers, *self.memory_unit.store_buffers)
        )

    def _fail(self, reason: str) -> None:
        self.note = reason
        self.halted = True


def _numbered(instruction: Instruction, index: int) -> Instruction:
    if not isinstance(instruction, Instruction):
        raise TypeError(f"Expected Instruction, got {type(instruction).__name__}")
    return replace(instruction, pc=index * 4)


def _format(instruction: Instruction) -> str:
    parts = [part for part in (instruction.destination, instruction.source1) if part]
    if instruction.source2 is not None:
        parts.append(instruction.source2)
        if instruction.immediate is not None:  # branch target PC
            parts.append(f"@{instruction.immediate}")
    elif instruction.immediate is not None:
        parts.append(f"#{instruction.immediate}")
    return " ".join([instruction.opcode, ", ".join(parts)]).strip()


def _station_view(station) -> dict[str, object]:
    return {
        "name": station.name,
        "unit": station.unit,
        "busy": station.busy,
        "opcode": station.instruction.opcode if station.instruction else None,
        "destination": station.destination,
        "value1": station.value1,
        "tag1": station.tag1,
        "value2": station.value2,
        "tag2": station.tag2,
        "remaining": station.remaining,
        "executing": station.executing,
        "finished": station.finished,
    }

"""Regular (in-order) 5-stage pipeline: IF, ID, EX, MEM, WB with full forwarding.

This is the "no out-of-order execution" architecture from the spec. It shares the
parser, register files, 2-bit predictor, memory and data cache with the Tomasulo
engine, and gives the GUI the same ``Snapshot`` plus a timing-sequence table in
the format of Tutorial 2 (one row per instruction, one column per cycle).

Stages and units
----------------
* IF, ID: one instruction each.
* Integer EX unit (ADDI, SUBI, address of loads/stores, branches): ``EX``, or
  ``EX1..EXn`` when the integer latency n > 1.
* Pipelined FP units, so a new operation may enter every cycle (DIV.D included):
  adder ``A1..An``, multiplier ``M1..Mn``, divider ``DIV1..DIVn``.
* MEM: loads and stores use the single data-cache port for hit latency cycles, or
  hit latency + miss penalty on a miss (``MEM`` or ``MEM1..MEMk``). Other
  instructions only pass through MEM.
* WB: one register-file write port (stores and branches write no register, so
  they do not need it).

Hazards
-------
* RAW, with full forwarding: a result can be used in the cycle after it is
  produced (end of the last EX stage for ALU/FP results, end of the last MEM
  cycle for loads). An instruction waits in ID until its operands will be
  ready when it enters EX. A store's data is only needed when it enters MEM.
* Branches are resolved at the end of ID, so a branch needs its operands when it
  enters ID and waits in IF until then (Tutorial 2, Exercise 1 C/D).
* WAW (FP units finish out of order): an instruction waits in ID while an older
  in-flight instruction with the same destination would write back after it.
* WAR cannot happen: operands are read in order, before any younger write.
* Structural hazards (the "special hardware for structural hazard detection"):
  stage slots and the cache port are checked every cycle; when several
  instructions want WB in the same cycle the oldest wins and the others wait
  in MEM (Tutorial 2, Exercise 2, cycle 11).

Branches use the shared 2-bit predictor (bits start at 11). The prediction is
made when the branch is fetched (the target is part of the instruction), so the
next fetch follows it. If the branch was mispredicted, the one instruction
fetched while it was in ID is flushed and fetch restarts at the right PC.

In the timing table a stage name marks the first cycle in that stage and ``s``
marks a cycle stalled in the same stage.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from src.branch import BRANCH_OPCODES, TwoBitPredictor
from src.branch.predictor import INSTRUCTION_BYTES
from src.engine.config import Config
from src.engine.snapshot import Snapshot
from src.issue.issue_stage import Instruction, RegisterFile
from src.memory.data_cache import DataCache
from src.memory.load_store_buffers import OPCODE_TO_DATA_TYPE
from src.memory.memory import Memory

CYCLE_LIMIT = 100_000
LOAD_OPCODES = frozenset({"LW", "LD", "L.D"})
STORE_OPCODES = frozenset({"SW", "SD", "S.D"})
FP_UNITS = {"ADD.D": ("add", "A"), "SUB.D": ("add", "A"), "MUL.D": ("mul", "M"),
            "DIV.D": ("div", "DIV")}
INT_OPCODES = frozenset({"ADDI", "SUBI"})
STALL = "s"


@dataclass(slots=True)
class _InFlight:
    sequence: int
    instruction: Instruction
    iteration: int
    stage: str = "IF"  # IF, ID, EX, MEM, WB
    ex_labels: list[str] = field(default_factory=list)
    ex_index: int = 0
    mem_left: int = 0
    mem_labels: list[str] = field(default_factory=list)
    mem_index: int = 0
    predicted_taken: bool = False
    address: int | None = None
    store_value: object = None
    store_ready: bool = False  # el store 5ad el data bta3to 5alas (store_value)
    result: object = None
    ready_cycle: int | None = None  # end of the cycle the result can be forwarded
    ex_end: int | None = None
    cells: dict[int, str] = field(default_factory=dict)
    flushed: bool = False
    finished: bool = False

    @property
    def opcode(self) -> str:
        return self.instruction.opcode.upper()

    @property
    def destination(self) -> str | None:
        if self.opcode in STORE_OPCODES or self.opcode in BRANCH_OPCODES:
            return None
        return self.instruction.destination.upper() if self.instruction.destination else None

    @property
    def unit(self) -> str:
        if self.opcode in FP_UNITS:
            return FP_UNITS[self.opcode][0]
        return "int"


class RegularPipeline:
    """Same public surface as ``TomasuloEngine``: load_program, step, run, snapshot."""

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()
        self.program: list[Instruction] = []
        self._initialize()

    # --- public API ---------------------------------------------------------

    def load_program(self, instructions: Sequence[Instruction]) -> None:
        if isinstance(instructions, (str, bytes)):
            raise TypeError("Pass parsed Instructions; parsing is the frontend's job")
        self.program = [replace(item, pc=index * INSTRUCTION_BYTES)
                        for index, item in enumerate(instructions)]
        self._initialize()
        self.halted = not self.program

    def reset(self) -> None:
        self.load_program(list(self.program))

    @property
    def pc(self) -> int:
        return self.fetch_index

    def step(self) -> Snapshot:
        self._advance()
        return self.snapshot()

    def run(self) -> Snapshot:
        while not self.halted:
            self._advance()
            if self.cycle > CYCLE_LIMIT:
                self._fail(f"Cycle limit {CYCLE_LIMIT} reached")
        return self.snapshot()

    # --- state --------------------------------------------------------------

    def _initialize(self) -> None:
        config = self.config
        self.fp_registers = RegisterFile.create(
            [f"F{i}" for i in range(config.fp_registers)], config.fp_initial_values
        )
        self.int_registers = RegisterFile.create(
            [f"R{i}" for i in range(config.int_registers)], config.int_initial_values
        )
        self.predictor = TwoBitPredictor()
        self.memory = Memory(size=config.memory_size, fill=config.memory_fill)
        self.cache = DataCache(
            self.memory, config.cache_size, config.block_size,
            config.cache_hit_latency, config.cache_miss_penalty,
        )
        self.cycle = 0
        self.halted = True
        self.note = ""
        self.fetch_index = 0
        self.mispredicts = 0
        self.stalls = 0
        self.records: list[_InFlight] = []  # every fetched instruction, in fetch order
        self._in_flight: list[_InFlight] = []
        self._next_sequence = 0
        self._fetch_count: dict[int, int] = {}

    def _fail(self, message: str) -> None:
        self.note = message
        self.halted = True

    # --- one clock cycle ----------------------------------------------------

    def _advance(self) -> None:
        if self.halted:
            return
        self.cycle += 1
        try:
            self._cycle()
        except Exception as exc:  # noqa: BLE001 - bad address, DIV by 0, ...
            self._fail(f"Cycle {self.cycle}: {exc}")
            return
        if all(item.finished for item in self._in_flight) and self.fetch_index >= len(self.program):
            self.halted = True

    def _cycle(self) -> None:
        t = self.cycle
        # 1. Instructions that were in WB last cycle have left the pipeline.
        self._in_flight = [item for item in self._in_flight if not item.finished]
        self._capture_store_data(t)

        wb_taken = False
        port_busy = False
        busy_slots: set[str] = set()  # slots taken for this cycle, e.g. "ID", "EX1@int", "A2"

        # 2. MEM -> WB (oldest first: one register-file write port).
        for item in self._sorted("MEM"):
            if item.mem_left > 0:
                item.mem_index += 1
                item.mem_left -= 1
                item.cells[t] = item.mem_labels[item.mem_index]
                port_busy = True
                if item.mem_left == 0:
                    self._finish_memory(item)
                continue
            if item.destination is None:
                self._write_back(item)  # store/branch: no register write, no port needed
            elif not wb_taken:
                wb_taken = True
                self._write_back(item)
            else:
                self._stall(item)

        # 3. EX units -> next EX stage or MEM (deepest first, then oldest).
        in_ex = sorted(self._sorted("EX"), key=lambda i: (-i.ex_index, i.sequence))
        for item in in_ex:
            if item.ex_index + 1 < len(item.ex_labels):
                slot = self._ex_slot(item, item.ex_index + 1)
                if slot in busy_slots:
                    self._stall(item)
                    busy_slots.add(self._ex_slot(item, item.ex_index))
                    continue
                item.ex_index += 1
                busy_slots.add(slot)
                item.cells[t] = item.ex_labels[item.ex_index]
                continue
            if item.opcode in LOAD_OPCODES | STORE_OPCODES:
                if port_busy or not self._store_data_ready(item, t):
                    self._stall(item)
                    busy_slots.add(self._ex_slot(item, item.ex_index))
                    continue
                port_busy = True
                self._enter_memory(item, t)
            else:
                item.stage = "MEM"
                item.cells[t] = "MEM"

        # 4. ID -> first EX stage.
        decoded = self._sorted("ID")
        id_free = True
        for item in decoded:
            slot = self._ex_slot(item, 0)
            if slot in busy_slots or not self._operands_ready(item, t) or self._waw(item, t):
                self._stall(item)
                id_free = False
                continue
            busy_slots.add(slot)
            self._start_execute(item, t)

        # 5. IF -> ID (a branch also needs its operands, since it resolves in ID).
        flush_after: _InFlight | None = None
        if_free = True
        for item in self._sorted("IF"):
            branch = item.opcode in BRANCH_OPCODES
            if not id_free or (branch and not self._branch_operands_ready(item, t)):
                self._stall(item)
                if_free = False
                continue
            item.stage = "ID"
            item.cells[t] = "ID"
            if branch:
                flush_after = item if self._resolve_branch(item) else None

        # 6. Fetch into IF.
        fetched = None
        if if_free and self.fetch_index < len(self.program):
            fetched = self._fetch(t)
        if flush_after is not None:
            if fetched is not None:
                fetched.flushed = True
                fetched.finished = True
            self.fetch_index = flush_after.result

    # --- stage helpers ------------------------------------------------------

    def _sorted(self, stage: str) -> list[_InFlight]:
        return sorted(
            (item for item in self._in_flight if item.stage == stage and not item.finished),
            key=lambda item: item.sequence,
        )

    def _stall(self, item: _InFlight) -> None:
        item.cells[self.cycle] = STALL
        self.stalls += 1

    @staticmethod
    def _ex_slot(item: _InFlight, index: int) -> str:
        return f"{item.unit}:{index}"

    def _latency(self, item: _InFlight) -> int:
        if item.opcode in FP_UNITS:
            unit = "mul" if item.opcode == "DIV.D" else FP_UNITS[item.opcode][0]
            return self.config.latency_of(item.opcode, unit) or 1
        if item.opcode in INT_OPCODES:
            return self.config.latency_of(item.opcode, "int") or 1
        return 1  # address calculation, branch pass-through

    def _fetch(self, t: int) -> _InFlight:
        instruction = self.program[self.fetch_index]
        count = self._fetch_count.get(instruction.pc, 0) + 1
        self._fetch_count[instruction.pc] = count
        item = _InFlight(self._next_sequence, instruction, count)
        self._next_sequence += 1
        item.cells[t] = "IF"
        self.records.append(item)
        self._in_flight.append(item)
        next_index = self.fetch_index + 1
        if item.opcode in BRANCH_OPCODES:
            item.predicted_taken = self.predictor.predict()
            if item.predicted_taken:
                next_index = instruction.immediate // INSTRUCTION_BYTES
        self.fetch_index = next_index
        return item

    def _producer(self, item: _InFlight, register: str) -> _InFlight | None:
        """Youngest older in-flight instruction that writes ``register``."""
        register = register.upper()
        best = None
        for other in self._in_flight:
            if (other.sequence < item.sequence and not other.flushed
                    and other.destination == register and not other.finished):
                if best is None or other.sequence > best.sequence:
                    best = other
        return best

    def _available(self, item: _InFlight, register: str | None, t: int) -> bool:
        """Can ``register`` be read (or forwarded) at the start of cycle ``t``?"""
        if register is None or register.upper() == "R0":
            return True
        producer = self._producer(item, register)
        return producer is None or (producer.ready_cycle is not None and producer.ready_cycle < t)

    def _value(self, item: _InFlight, register: str) -> object:
        register = register.upper()
        if register == "R0":
            return 0
        producer = self._producer(item, register)
        if producer is not None:
            return producer.result
        registers = self.fp_registers if register.startswith("F") else self.int_registers
        return registers.values[register]

    def _sources(self, item: _InFlight) -> list[str]:
        """Registers needed when the instruction enters EX."""
        instruction = item.instruction
        if item.opcode in LOAD_OPCODES | STORE_OPCODES | INT_OPCODES:
            return [instruction.source1]
        if item.opcode in FP_UNITS:
            return [instruction.source1, instruction.source2]
        return []

    def _operands_ready(self, item: _InFlight, t: int) -> bool:
        return all(self._available(item, register, t) for register in self._sources(item))

    def _branch_operands_ready(self, item: _InFlight, t: int) -> bool:
        instruction = item.instruction
        return (self._available(item, instruction.source1, t)
                and self._available(item, instruction.source2, t))

    def _capture_store_data(self, t: int) -> None:
        """A store takes its data the first cycle it is available (WAR safe).

        El store bey2ra el data bta3to mot2a5ar (fel MEM). Law estana 3ashan cache
        miss, instruction ba3do momken te3mel WB lel register da abl ma howa yo2af
        fel MEM (masalan: S.D F0 wa2ef, w ADD.D F0 ba3do 5eles). Fa el store lazem
        ya5od el value awel ma teb2a gahza, abl ay WB fel cycle di.
        """
        for item in self._in_flight:
            if (item.opcode in STORE_OPCODES and not item.store_ready and not item.flushed
                    and item.stage in ("ID", "EX")
                    and self._available(item, item.instruction.destination, t)):
                item.store_value = self._value(item, item.instruction.destination)
                item.store_ready = True

    def _store_data_ready(self, item: _InFlight, t: int) -> bool:
        if item.opcode not in STORE_OPCODES:
            return True
        return self._available(item, item.instruction.destination, t)

    def _expected_writeback(self, item: _InFlight) -> int | None:
        if item.stage in ("WB",) or item.finished:
            return 0
        if item.stage == "MEM":
            return self.cycle + max(item.mem_left, 0) + 1
        if item.stage == "EX" and item.opcode not in LOAD_OPCODES and item.ex_end is not None:
            return item.ex_end + 2
        return None  # a load whose cache latency is not known yet

    def _waw(self, item: _InFlight, t: int) -> bool:
        destination = item.destination
        if destination is None:
            return False
        mine = t + self._latency(item) + 1
        for other in self._in_flight:
            if (other.sequence < item.sequence and not other.flushed and not other.finished
                    and other.destination == destination):
                theirs = self._expected_writeback(other)
                if theirs is None or theirs > mine:
                    return True
        return False

    def _start_execute(self, item: _InFlight, t: int) -> None:
        latency = self._latency(item)
        if item.opcode in FP_UNITS:
            prefix = FP_UNITS[item.opcode][1]
            item.ex_labels = [f"{prefix}{index}" for index in range(1, latency + 1)]
        elif latency == 1:
            item.ex_labels = ["EX"]
        else:
            item.ex_labels = [f"EX{index}" for index in range(1, latency + 1)]
        item.ex_index = 0
        item.stage = "EX"
        item.cells[t] = item.ex_labels[0]
        item.ex_end = t + latency - 1
        instruction = item.instruction
        opcode = item.opcode
        if opcode in LOAD_OPCODES | STORE_OPCODES:
            item.address = int(self._value(item, instruction.source1)) + int(instruction.immediate)
        elif opcode in INT_OPCODES:
            base = int(self._value(item, instruction.source1))
            immediate = int(instruction.immediate)
            item.result = base + immediate if opcode == "ADDI" else base - immediate
            item.ready_cycle = item.ex_end
        elif opcode in FP_UNITS:
            item.result = _fp(opcode, self._value(item, instruction.source1),
                              self._value(item, instruction.source2))
            item.ready_cycle = item.ex_end

    def _enter_memory(self, item: _InFlight, t: int) -> None:
        data_type = OPCODE_TO_DATA_TYPE[item.opcode]
        latency = self.cache.begin_access(item.address, data_type)
        item.stage = "MEM"
        item.mem_labels = ["MEM"] if latency == 1 else [f"MEM{i}" for i in range(1, latency + 1)]
        item.mem_index = 0
        item.mem_left = latency - 1
        item.cells[t] = item.mem_labels[0]
        if item.opcode in STORE_OPCODES and not item.store_ready:
            item.store_value = self._value(item, item.instruction.destination)
            item.store_ready = True
        if item.mem_left == 0:
            self._finish_memory(item)

    def _finish_memory(self, item: _InFlight) -> None:
        data_type = OPCODE_TO_DATA_TYPE[item.opcode]
        if item.opcode in LOAD_OPCODES:
            item.result = self.cache.read(item.address, data_type, self.cycle, count=False)
            item.ready_cycle = self.cycle
        else:
            self.cache.write(item.address, item.store_value, data_type, self.cycle, count=False)

    def _write_back(self, item: _InFlight) -> None:
        item.stage = "WB"
        item.cells[self.cycle] = "WB"
        item.finished = True
        destination = item.destination
        if destination is not None and destination != "R0":
            registers = self.fp_registers if destination.startswith("F") else self.int_registers
            value = item.result
            registers.values[destination] = float(value) if destination.startswith("F") else value

    def _resolve_branch(self, item: _InFlight) -> bool:
        """Resolve at the end of ID; returns True on a mispredict (flush + redirect)."""
        instruction = item.instruction
        equal = self._value(item, instruction.source1) == self._value(item, instruction.source2)
        taken = (not equal) if item.opcode == "BNE" else equal
        self.predictor.update(taken)
        target = instruction.immediate // INSTRUCTION_BYTES
        correct = target if taken else instruction.pc // INSTRUCTION_BYTES + 1
        item.result = correct
        item.ready_cycle = None
        if taken != item.predicted_taken:
            self.mispredicts += 1
            return True
        return False

    # --- snapshot -----------------------------------------------------------

    def timing_rows(self) -> list[dict[str, object]]:
        return [
            {
                "sequence": item.sequence,
                "pc": item.instruction.pc,
                "iteration": item.iteration,
                "text": _format(item.instruction),
                "cells": dict(item.cells),
                "flushed": item.flushed,
            }
            for item in self.records
        ]

    def _stats(self) -> dict[str, object]:
        rows = []
        completed = 0
        for item in self.records:
            cells = item.cells
            ex = [c for c, label in cells.items() if label not in ("IF", "ID", "WB", STALL)
                  and not label.startswith("MEM")]
            wb = next((c for c, label in cells.items() if label == "WB"), None)
            completed += wb is not None
            rows.append({
                "sequence": item.sequence, "iteration": item.iteration, "flushed": item.flushed,
                "pc": item.instruction.pc, "text": _format(item.instruction),
                "issue": next((c for c, label in cells.items() if label == "ID"), None),
                "exec_start": min(ex) if ex else None, "exec_end": max(ex) if ex else None,
                "writeback": wb,
            })
        return {
            "cycle": self.cycle,
            "ipc": completed / self.cycle if self.cycle else 0.0,
            "completed": completed,
            "issued": len(self.records),
            "flushed": sum(item.flushed for item in self.records),
            "stalls": self.stalls,
            "cdb_conflicts": 0,
            "mispredicts": self.mispredicts,
            "instructions": rows,
        }

    def snapshot(self) -> Snapshot:
        pending = {}
        for item in sorted(self._in_flight, key=lambda i: i.sequence):
            if item.destination and not item.flushed and not item.finished:
                pending[item.destination] = _format(item.instruction)
        return Snapshot(
            cycle=self.cycle,
            pc=self.fetch_index,
            halted=self.halted,
            note=self.note,
            queue=tuple({"index": i, "pc": ins.pc, "text": _format(ins)}
                        for i, ins in enumerate(self.program)),
            stations=(),
            load_buffer=(),
            store_buffer=(),
            registers={
                "F": dict(self.fp_registers.values),
                "R": dict(self.int_registers.values),
                "status": pending,
            },
            cache=self.cache.snapshot(),
            predictor=self.predictor.snapshot(),
            stats=self._stats(),
            memory=tuple(self.memory.snapshot()),
            mode="pipeline",
            pipeline=tuple(self.timing_rows()),
            flushed=sum(item.flushed for item in self.records),
        )


def _fp(opcode: str, value1: object, value2: object) -> float:
    a, b = float(value1), float(value2)
    if opcode == "ADD.D":
        return a + b
    if opcode == "SUB.D":
        return a - b
    if opcode == "MUL.D":
        return a * b
    if b == 0:
        raise ZeroDivisionError("DIV.D cannot divide by zero")
    return a / b


def _format(instruction: Instruction) -> str:
    opcode = instruction.opcode.upper()
    if opcode in LOAD_OPCODES | STORE_OPCODES:
        return f"{opcode} {instruction.destination}, {instruction.immediate}({instruction.source1})"
    if opcode in BRANCH_OPCODES:
        return f"{opcode} {instruction.source1}, {instruction.source2}, @{instruction.immediate}"
    if opcode in INT_OPCODES:
        return f"{opcode} {instruction.destination}, {instruction.source1}, #{instruction.immediate}"
    return f"{opcode} {instruction.destination}, {instruction.source1}, {instruction.source2}"

"""The cycle-by-cycle Tomasulo engine.

One ``step()`` is one clock cycle. Stage order is fixed: writeback, execute,
memory, branch, issue, fetch, stats. The engine owns all architectural state and
hands the outside world an immutable ``Snapshot``; nothing reads engine internals.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from src.execute.alu import CompletedResult, ExecutionUnit
from src.issue.issue_stage import Instruction, IssueStage, RegisterFile

from .config import Config
from .snapshot import Snapshot
from .stats import StatsCollector

CYCLE_LIMIT = 100_000


class TomasuloEngine:
    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()
        self._initialize()

    def load_program(self, instructions: Sequence[Instruction]) -> None:
        if isinstance(instructions, (str, bytes)):
            raise TypeError("Pass parsed Instructions; parsing is the frontend's job")
        program = [_numbered(instruction, index) for index, instruction in enumerate(instructions)]
        self._initialize()
        self.program = program
        self.halted = not program

    def reset(self) -> None:
        program = self.program
        self._initialize()
        self.program = program
        self.halted = not program

    def step(self) -> Snapshot:
        if self.halted:
            return self.snapshot()

        self.cycle += 1
        self.broadcast = None

        self._writeback_stage()
        self._execute_stage()
        self._memory_stage()
        self._branch_stage()
        issued = self._issue_stage()
        self._fetch_stage(issued)
        self.stats.tick()

        if self.pc >= len(self.program) and not any(
            station.busy for station in self.issue_stage.stations
        ):
            self.halted = True
        return self.snapshot()

    def run(self) -> Snapshot:
        while not self.halted:
            self.step()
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
            load_buffer=(),
            store_buffer=(),
            registers={
                "F": dict(self.fp_registers.values),
                "R": dict(self.int_registers.values),
                "status": {**self.fp_registers.status, **self.int_registers.status},
            },
            cache=(),
            predictor=(),
            stats=self.stats.to_dict(),
            broadcast=self.broadcast,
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
        self.stats = StatsCollector()
        self.program: list[Instruction] = []
        self.pc = 0
        self.cycle = 0
        self.halted = True
        self.note = ""
        self.broadcast: dict[str, object] | None = None
        self._pending: dict[str, CompletedResult] = {}
        self._issue_order: dict[str, int] = {}
        self._exec_started: set[str] = set()
        self._next_sequence = 0

    def _writeback_stage(self) -> None:
        """Publish one finished result per cycle; oldest station wins the CDB."""
        if not self._pending:
            return
        tag = min(self._pending, key=lambda item: self._issue_order.get(item, 0))
        result = self._pending.pop(tag)
        destination = result.destination or ""
        registers = self.fp_registers if destination.startswith("F") else self.int_registers
        registers.write_if_current(destination, tag, result.value)
        self.issue_stage.receive_broadcast(tag, result.value)
        self._issue_order.pop(tag, None)
        self._exec_started.discard(tag)
        self.stats.record_writeback(result.instruction.pc, self.cycle)
        self.broadcast = {
            "tag": tag,
            "destination": destination,
            "value": result.value,
        }

    def _execute_stage(self) -> None:
        results = self.execution.step(self.issue_stage.stations)
        self._pending = {result.tag: result for result in results}
        for station in self.issue_stage.stations:
            if station.busy and station.executing and station.name not in self._exec_started:
                self._exec_started.add(station.name)
                self.stats.record_exec_start(station.instruction.pc, self.cycle)
        for result in results:
            self.stats.record_exec_end(result.instruction.pc, self.cycle)

    def _memory_stage(self) -> None:
        # shortcut: loads/stores are not in the issue stage yet, add when the
        # memory buffers land so the cache steps here, before issue.
        return

    def _branch_stage(self) -> None:
        # shortcut: no branch resolution or mispredict flush yet, add together
        # with the predictor and a PC that can leave instruction order.
        return

    def _issue_stage(self) -> bool:
        if self.pc >= len(self.program):
            return False
        instruction = self.program[self.pc]
        opcode = instruction.opcode.strip().upper()
        if opcode not in IssueStage.UNIT_FOR_OPCODE:
            self._fail(f"{opcode} at pc {instruction.pc} is not supported by the issue stage")
            return False
        if self.config.in_order and any(
            station.busy for station in self.issue_stage.stations
        ):
            self.stats.record_stall()
            return False
        station = self.issue_stage.issue(instruction)
        if station is None:
            self.stats.record_stall()
            return False
        self.stats.record_issue(instruction.pc, self.cycle, _format(instruction))
        self._issue_order[station.name] = self._next_sequence
        self._next_sequence += 1
        return True

    def _fetch_stage(self, issued: bool) -> None:
        if issued:
            self.pc += 1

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

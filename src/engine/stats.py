"""Per-instruction timing records and run-level counters."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class InstructionRecord:
    pc: int
    text: str = ""
    issue: int | None = None
    exec_start: int | None = None
    exec_end: int | None = None
    writeback: int | None = None

    @property
    def complete(self) -> bool:
        return self.writeback is not None

    def to_dict(self) -> dict[str, object]:
        return {
            "pc": self.pc,
            "text": self.text,
            "issue": self.issue,
            "exec_start": self.exec_start,
            "exec_end": self.exec_end,
            "writeback": self.writeback,
        }


@dataclass(slots=True)
class StatsCollector:
    cycle: int = 0
    records: dict[int, InstructionRecord] = field(default_factory=dict)
    stalls: int = 0
    mispredicts: int = 0

    def record_issue(self, pc: int, cycle: int | None = None, text: str = "") -> InstructionRecord:
        record = self.records.setdefault(pc, InstructionRecord(pc))
        record.text = text or record.text
        record.issue = self.cycle if cycle is None else cycle
        return record

    def record_exec_start(self, pc: int, cycle: int | None = None) -> None:
        record = self._record(pc)
        if record.exec_start is None:
            record.exec_start = self.cycle if cycle is None else cycle

    def record_exec_end(self, pc: int, cycle: int | None = None) -> None:
        record = self._record(pc)
        if record.exec_end is None:
            record.exec_end = self.cycle if cycle is None else cycle

    def record_writeback(self, pc: int, cycle: int | None = None) -> None:
        current = self.cycle if cycle is None else cycle
        record = self._record(pc)
        if record.exec_end is None:
            record.exec_end = current
        record.writeback = current

    def record_stall(self, cycles: int = 1) -> None:
        if type(cycles) is not int or cycles < 0:
            raise ValueError("stall cycles must be a non-negative integer")
        self.stalls += cycles

    def record_mispredict(self) -> None:
        self.mispredicts += 1

    def tick(self) -> int:
        self.cycle += 1
        return self.cycle

    @property
    def completed(self) -> int:
        return sum(1 for record in self.records.values() if record.complete)

    @property
    def ipc(self) -> float:
        return self.completed / self.cycle if self.cycle else 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "cycle": self.cycle,
            "ipc": self.ipc,
            "completed": self.completed,
            "issued": len(self.records),
            "stalls": self.stalls,
            "mispredicts": self.mispredicts,
            "instructions": [record.to_dict() for record in self.records.values()],
        }

    def _record(self, pc: int) -> InstructionRecord:
        return self.records.setdefault(pc, InstructionRecord(pc))

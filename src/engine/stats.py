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
    # sequence = rakam el issue (0, 1, 2, ...): row le kol instruction etba3atet,
    # 7atta law nafs el satr gowa loop
    sequence: int | None = None
    # iteration = el marra kam elly el pc da yet3emlo issue (1 = awel loop, 2 = tany loop)
    iteration: int = 1
    # resolved = 5elset men gheir CDB (branch); flushed = etshalet ba3d mispredict
    resolved: bool = False
    flushed: bool = False

    @property
    def complete(self) -> bool:
        if self.flushed:
            return False
        return self.writeback is not None or self.resolved

    def to_dict(self) -> dict[str, object]:
        return {
            "sequence": self.sequence,
            "iteration": self.iteration,
            "flushed": self.flushed,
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
    # cycles feeha akter men result kanou 3ayzeen el CDB (wa7ed yeksab, el ba2y yestanna)
    cdb_conflicts: int = 0
    # pc -> kam marra et3amalo issue (mesh flushed), 3ashan el iteration number
    _issued_per_pc: dict[int, int] = field(default_factory=dict)

    # Kol record_* betakhod "sequence": law mawgood howa el key (row le kol iteration),
    # law None nesta5dem el pc zay zaman (3ashan el old tests teshta8al).
    def record_issue(
        self, pc: int, cycle: int | None = None, text: str = "", sequence: int | None = None
    ) -> InstructionRecord:
        key = pc if sequence is None else sequence
        iteration = 1
        if sequence is not None and key not in self.records:
            # el iteration = kam marra el pc da et3amalo issue abl keda (mesh flushed) + 1
            iteration = self._issued_per_pc.get(pc, 0) + 1
            self._issued_per_pc[pc] = iteration
        elif key in self.records:
            iteration = self.records[key].iteration
        record = self.records.setdefault(key, InstructionRecord(pc, sequence=sequence))
        record.iteration = iteration
        record.text = text or record.text
        record.issue = self.cycle if cycle is None else cycle
        return record

    def record_exec_start(
        self, pc: int, cycle: int | None = None, sequence: int | None = None
    ) -> None:
        record = self._record(pc, sequence)
        if record.exec_start is None:
            record.exec_start = self.cycle if cycle is None else cycle

    def record_exec_end(
        self, pc: int, cycle: int | None = None, sequence: int | None = None
    ) -> None:
        record = self._record(pc, sequence)
        if record.exec_end is None:
            record.exec_end = self.cycle if cycle is None else cycle

    def record_writeback(
        self, pc: int, cycle: int | None = None, sequence: int | None = None
    ) -> None:
        current = self.cycle if cycle is None else cycle
        record = self._record(pc, sequence)
        if record.exec_end is None:
            record.exec_end = current
        record.writeback = current

    def record_resolved(self, pc: int, sequence: int | None = None) -> None:
        """Branch 5elset: malhash writeback bas hya complete (bte2ra fel IPC)."""
        self._record(pc, sequence).resolved = True

    def record_flush(self, sequence: int) -> None:
        """Instruction etshalet ba3d mispredict: tefdal fel table bas matet3edsh complete."""
        record = self.records.get(sequence)
        if record is not None and not record.flushed:
            record.flushed = True
            # el row da mayet3edsh fel iterations el gaya
            self._issued_per_pc[record.pc] = self._issued_per_pc.get(record.pc, 1) - 1

    def record_cdb_conflict(self) -> None:
        self.cdb_conflicts += 1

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
            "flushed": sum(1 for record in self.records.values() if record.flushed),
            "stalls": self.stalls,
            "cdb_conflicts": self.cdb_conflicts,
            "mispredicts": self.mispredicts,
            "instructions": [record.to_dict() for record in self.records.values()],
        }

    def _record(self, pc: int, sequence: int | None = None) -> InstructionRecord:
        key = pc if sequence is None else sequence
        return self.records.setdefault(key, InstructionRecord(pc, sequence=sequence))

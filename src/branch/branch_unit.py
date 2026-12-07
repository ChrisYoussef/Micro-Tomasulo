"""Integer branch execution (BNE / BEQ) in the integer reservation stations.

Branches are integer instructions, so they occupy the same ``INT`` reservation
stations as ADDI/SUBI. A branch has no destination register: it compares two
integer registers and decides where fetch goes next. It never uses the CDB.

Sharing works without changing the issue stage or the ALU:

* ``IssueStage.issue`` only picks stations that are not busy, so it never
  overwrites a station holding a branch.
* ``ExecutionUnit.step`` skips stations without a destination, so the ALU leaves
  branches alone; this unit counts them down and resolves them instead.
* ``IssueStage.receive_broadcast`` wakes every busy station, so a branch waiting
  for R1 gets its value from the CDB like any other instruction.

Branch format (from the parser): ``Instruction("BNE", None, "R1", "R2", immediate=target)``
where ``target`` is the byte PC of the label (instruction index * 4).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from src.issue.issue_stage import Instruction, RegisterFile, ReservationStation

from .predictor import INSTRUCTION_BYTES

BRANCH_OPCODES = frozenset({"BNE", "BEQ"})


@dataclass(frozen=True, slots=True)
class BranchOutcome:
    tag: str
    sequence: int
    instruction: Instruction
    predicted_taken: bool
    taken: bool
    target_pc: int
    next_pc: int  # the PC fetch should have gone to

    @property
    def mispredicted(self) -> bool:
        return self.predicted_taken != self.taken


class BranchUnit:
    def __init__(
        self,
        int_registers: RegisterFile,
        stations: Sequence[ReservationStation],
        latency: int | None,
    ) -> None:
        """``stations`` is the shared pool, e.g. the issue stage's ``int`` stations."""
        if latency is not None and (type(latency) is not int or latency < 1):
            raise ValueError("Branch latency must be a positive integer")
        self.int_registers = int_registers
        self.stations = list(stations)
        self.latency = latency
        # ReservationStation uses slots, so per-branch bookkeeping lives here,
        # keyed by the name of the station the branch occupies.
        self._sequence: dict[str, int] = {}
        self._predicted: dict[str, bool] = {}

    def validate(self, instruction: Instruction) -> None:
        opcode = instruction.opcode.strip().upper() if isinstance(instruction.opcode, str) else ""
        if opcode not in BRANCH_OPCODES:
            raise ValueError(f"Unsupported branch opcode {instruction.opcode!r}")
        if instruction.destination is not None:
            raise ValueError(f"{opcode} has no destination register")
        for role, name in (("First", instruction.source1), ("Second", instruction.source2)):
            if not isinstance(name, str) or name.upper() not in self.int_registers.values:
                raise ValueError(f"{role} source of {opcode} must be an integer register")
        target = instruction.immediate
        if type(target) is not int or target < 0 or target % INSTRUCTION_BYTES:
            raise ValueError(
                f"{opcode} target must be a non-negative byte PC (multiple of 4), got {target!r}"
            )

    def issue(
        self, instruction: Instruction, sequence: int, predicted_taken: bool
    ) -> ReservationStation | None:
        """Place a branch in a free integer station; ``None`` means all are busy (stall)."""
        self.validate(instruction)
        station = next((item for item in self.stations if not item.busy), None)
        if station is None:
            return None
        value1, tag1 = self.int_registers.read(instruction.source1)
        value2, tag2 = self.int_registers.read(instruction.source2)
        station.busy = True
        station.instruction = instruction
        station.destination = None
        station.value1, station.tag1 = value1, tag1
        station.value2, station.tag2 = value2, tag2
        self._sequence[station.name] = sequence
        self._predicted[station.name] = predicted_taken
        return station

    def holds_branch(self, station: ReservationStation) -> bool:
        return station.name in self._sequence

    def active_stations(self) -> list[ReservationStation]:
        return [station for station in self.stations if self.holds_branch(station)]

    def step(self, may_execute: Callable[[int], bool]) -> list[BranchOutcome]:
        """Advance branch execution by one cycle and return branches resolved now.

        ``may_execute(sequence)`` is asked before a branch *starts*; it says no for a
        branch that sits behind an older unresolved branch. A started branch counts
        down like an ALU op (latency 1 resolves on its first execution cycle).
        Resolved stations are freed and returned oldest first.
        """
        resolved: list[BranchOutcome] = []
        for station in self.active_stations():
            if not station.operands_ready:
                continue
            sequence = self._sequence[station.name]
            if not station.executing:
                if not may_execute(sequence):
                    continue
                if self.latency is None:
                    raise ValueError("No latency configured for branches")
                station.remaining = self.latency
                station.executing = True
            assert station.remaining is not None
            station.remaining -= 1
            if station.remaining == 0:
                resolved.append(self._resolve(station, sequence))
        return sorted(resolved, key=lambda outcome: outcome.sequence)

    def _resolve(self, station: ReservationStation, sequence: int) -> BranchOutcome:
        instruction = station.instruction
        assert instruction is not None
        opcode = instruction.opcode.strip().upper()
        equal = station.value1 == station.value2
        taken = (not equal) if opcode == "BNE" else equal
        target = instruction.immediate
        assert isinstance(target, int)
        outcome = BranchOutcome(
            tag=station.name,
            sequence=sequence,
            instruction=instruction,
            predicted_taken=self._predicted[station.name],
            taken=taken,
            target_pc=target,
            next_pc=target if taken else instruction.pc + INSTRUCTION_BYTES,
        )
        self.clear(station)
        return outcome

    def clear(self, station: ReservationStation) -> None:
        self._sequence.pop(station.name, None)
        self._predicted.pop(station.name, None)
        station.clear()

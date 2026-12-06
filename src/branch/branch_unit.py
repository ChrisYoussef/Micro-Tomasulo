"""Branch reservation stations and integer branch execution (BNE / BEQ).

Branches get their own station pool (``BR1``, ``BR2``, ...) because they have no
destination register: they compare two integer registers and decide where fetch
goes next. They never use the CDB, so they never compete for it.

Branch format (from the parser): ``Instruction("BNE", None, "R1", "R2", immediate=target)``
where ``target`` is the byte PC of the label (instruction index * 4).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from src.issue.issue_stage import Instruction, Operand, RegisterFile, ReservationStation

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
    def __init__(self, int_registers: RegisterFile, count: int, latency: int | None) -> None:
        if type(count) is not int or count < 0:
            raise ValueError("Branch station count must be a non-negative integer")
        if latency is not None and (type(latency) is not int or latency < 1):
            raise ValueError("Branch latency must be a positive integer")
        self.int_registers = int_registers
        self.latency = latency
        self.stations = [ReservationStation(f"BR{i + 1}", "branch") for i in range(count)]
        # ReservationStation uses slots, so per-branch bookkeeping lives here.
        self._sequence: dict[str, int] = {}
        self._predicted: dict[str, bool] = {}

    @staticmethod
    def is_branch(instruction: Instruction) -> bool:
        return isinstance(instruction.opcode, str) and (
            instruction.opcode.strip().upper() in BRANCH_OPCODES
        )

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
        """Place a branch in a free station; ``None`` means the pool is full (stall)."""
        self.validate(instruction)
        station = next((item for item in self.stations if not item.busy), None)
        if station is None:
            return None
        value1, tag1 = self.int_registers.read(instruction.source1)
        value2, tag2 = self.int_registers.read(instruction.source2)
        station.busy = True
        station.instruction = instruction
        station.value1, station.tag1 = value1, tag1
        station.value2, station.tag2 = value2, tag2
        self._sequence[station.name] = sequence
        self._predicted[station.name] = predicted_taken
        return station

    def capture(self, tag: str, value: Operand) -> None:
        """Snoop the CDB, like every other station does."""
        for station in self.stations:
            if station.busy:
                station.capture(tag, value)

    def sequence_of(self, station: ReservationStation) -> int:
        return self._sequence[station.name]

    def step(self, may_execute: Callable[[int], bool]) -> list[BranchOutcome]:
        """Advance branch execution by one cycle and return branches resolved now.

        ``may_execute(sequence)`` is asked before a branch *starts*; it says no for a
        branch that sits behind an older unresolved branch. A started branch counts
        down like an ALU op (latency 1 resolves on its first execution cycle).
        Resolved stations are freed and returned oldest first.
        """
        resolved: list[BranchOutcome] = []
        for station in self.stations:
            if not station.busy or not station.operands_ready:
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

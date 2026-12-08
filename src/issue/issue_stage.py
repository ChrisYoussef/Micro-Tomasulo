"""Tomasulo instruction issue, reservation stations, and register state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

Operand: TypeAlias = float | int | None


@dataclass(frozen=True, slots=True)
class Instruction:
    opcode: str
    destination: str | None = None
    source1: str | None = None
    source2: str | None = None
    immediate: int | float | None = None
    pc: int = 0


@dataclass(slots=True)
class RegisterFile:
    """Register values and the station tag currently producing each value."""

    values: dict[str, Operand]
    status: dict[str, str | None]

    def __post_init__(self) -> None:
        # MIPS R0 is an architectural constant, even if a caller preloads it.
        if "R0" in self.values:
            self.values["R0"] = 0
            self.status["R0"] = None

    @classmethod
    def create(
        cls, names: list[str] | tuple[str, ...], initial_values: dict[str, Operand] | None = None
    ) -> RegisterFile:
        normalized_initials = {
            name.upper(): value for name, value in (initial_values or {}).items()
        }
        return cls(
            {
                name.upper(): normalized_initials.get(name.upper(), 0)
                for name in names
            },
            {name.upper(): None for name in names},
        )

    def read(self, name: str) -> tuple[Operand, str | None]:
        key = name.upper()
        if key not in self.values:
            raise KeyError(f"Unknown register {name!r}")
        if key == "R0":
            return 0, None
        tag = self.status[key]
        return (None, tag) if tag is not None else (self.values[key], None)

    def rename(self, name: str, tag: str) -> None:
        key = name.upper()
        if key not in self.values:
            raise KeyError(f"Unknown register {name!r}")
        if key == "R0":
            return
        self.status[key] = tag

    def write_if_current(self, name: str, tag: str, value: Operand) -> bool:
        """Safely update a register only if ``tag`` remains its current producer."""
        key = name.upper()
        if key not in self.values:
            raise KeyError(f"Unknown register {name!r}")
        if key == "R0":
            return False
        if self.status[key] != tag:
            return False
        self.values[key] = value
        self.status[key] = None
        return True


@dataclass(slots=True)
class ReservationStation:
    name: str
    unit: str
    busy: bool = False
    instruction: Instruction | None = None
    destination: str | None = None
    value1: Operand = None
    tag1: str | None = None
    value2: Operand = None
    tag2: str | None = None
    remaining: int | None = None
    executing: bool = False
    finished: bool = False
    result: Operand = None

    @property
    def operands_ready(self) -> bool:
        return self.busy and self.tag1 is None and self.tag2 is None

    def capture(self, tag: str, value: Operand) -> None:
        if self.tag1 == tag:
            self.value1, self.tag1 = value, None
        if self.tag2 == tag:
            self.value2, self.tag2 = value, None

    def clear(self) -> None:
        self.busy = False
        self.instruction = None
        self.destination = None
        self.value1 = self.value2 = None
        self.tag1 = self.tag2 = None
        self.remaining = None
        self.executing = False
        self.finished = False
        self.result = None


class IssueStage:
    """Allocate typed stations, read/forward operands, and rename destinations.

    Station counts use ``add``, ``mul``, and ``int`` keys. Passing ``None`` uses
    the default sizes; an empty dictionary intentionally creates no stations.
    """

    UNIT_FOR_OPCODE = {
        "ADD.D": "add",
        "SUB.D": "add",
        "MUL.D": "mul",
        "DIV.D": "mul",
        "ADDI": "int",
        "SUBI": "int",
    }

    def __init__(
        self,
        fp_registers: RegisterFile,
        int_registers: RegisterFile,
        station_counts: dict[str, int] | None = None,
    ) -> None:
        self.fp_registers = fp_registers
        self.int_registers = int_registers
        if station_counts is None:
            station_counts = {"add": 3, "mul": 2, "int": 2}
        if not isinstance(station_counts, dict):
            raise TypeError("Reservation station counts must be a dictionary")
        for unit, count in station_counts.items():
            if unit not in {"add", "mul", "int"}:
                raise ValueError(f"Unsupported reservation station unit {unit!r}")
            if type(count) is not int or count < 0:
                raise ValueError(f"Station count for {unit!r} must be a non-negative integer")
        self.stations = [
            ReservationStation(f"{unit.upper()}{i + 1}", unit)
            for unit, count in station_counts.items()
            for i in range(count)
        ]

    def _register_file(self, name: str) -> RegisterFile:
        if not isinstance(name, str) or not name:
            raise ValueError(f"Invalid register name {name!r}")
        key = name.upper()
        if key.startswith("F"):
            return self.fp_registers
        if key.startswith("R"):
            return self.int_registers
        raise ValueError(f"Unsupported register name {name!r}")

    def _validate_register(self, name: str, expected_bank: str, role: str) -> RegisterFile:
        registers = self._register_file(name)
        if not name.upper().startswith(expected_bank):
            raise ValueError(f"{role} {name!r} must be an {expected_bank}-register")
        key = name.upper()
        if key not in registers.values or key not in registers.status:
            raise ValueError(f"Unknown {role.lower()} register {name!r}")
        return registers

    def _validate_instruction(
        self, instruction: Instruction
    ) -> tuple[str, str, RegisterFile, Operand, str | None, Operand, str | None, str]:
        if not isinstance(instruction, Instruction):
            raise TypeError("instruction must be an Instruction")
        if not isinstance(instruction.opcode, str) or not instruction.opcode.strip():
            raise ValueError("Instruction opcode must be a non-empty string")
        if type(instruction.pc) is not int or instruction.pc < 0:
            raise ValueError("Instruction PC must be a non-negative integer")
        opcode = instruction.opcode.strip().upper()
        try:
            unit = self.UNIT_FOR_OPCODE[opcode]
        except KeyError as exc:
            raise ValueError(f"Unsupported issue opcode {instruction.opcode!r}") from exc

        bank = "F" if unit in {"add", "mul"} else "R"
        if instruction.destination is None or instruction.source1 is None:
            raise ValueError(f"{opcode} requires a destination and first source")
        destination_file = self._validate_register(instruction.destination, bank, "Destination")
        source1_file = self._validate_register(instruction.source1, bank, "First source")
        value1, tag1 = source1_file.read(instruction.source1)

        if unit == "int":
            if instruction.source2 is not None:
                raise ValueError(f"{opcode} takes an immediate, not a second register")
            if type(instruction.immediate) is not int:
                raise ValueError(f"{opcode} immediate must be an integer")
            value2, tag2 = instruction.immediate, None
        else:
            if instruction.immediate is not None:
                raise ValueError(f"{opcode} does not accept an immediate")
            if instruction.source2 is None:
                raise ValueError(f"{opcode} requires a second source")
            source2_file = self._validate_register(instruction.source2, bank, "Second source")
            value2, tag2 = source2_file.read(instruction.source2)

        return (
            opcode,
            unit,
            destination_file,
            value1,
            tag1,
            value2,
            tag2,
            instruction.destination.upper(),
        )

    def issue(self, instruction: Instruction) -> ReservationStation | None:
        # Validate the complete instruction before selecting or mutating a station.
        _, unit, destination_file, value1, tag1, value2, tag2, destination = (
            self._validate_instruction(instruction)
        )
        station = next((item for item in self.stations if item.unit == unit and not item.busy), None)
        if station is None:
            return None

        station.busy = True
        station.instruction = instruction
        station.destination = destination
        station.value1, station.tag1 = value1, tag1
        station.value2, station.tag2 = value2, tag2
        destination_file.rename(destination, station.name)
        return station

    def receive_broadcast(self, tag: str, value: Operand) -> None:
        """Receive a CDB broadcast, wake dependents, and retire its producer.

        Person 3 chooses and publishes the broadcast, then calls this method.
        Person 3 also performs architectural register-file writeback.
        """
        if not isinstance(tag, str) or not tag:
            raise ValueError("Broadcast tag must be a non-empty string")
        producer = next((station for station in self.stations if station.name == tag), None)
        if producer is None or not producer.busy:
            raise ValueError(f"Unknown or inactive reservation station tag {tag!r}")
        if not producer.finished:
            raise ValueError(f"Station {tag!r} broadcast before producing a result")

        for station in self.stations:
            if station.busy:
                station.capture(tag, value)
        producer.clear()

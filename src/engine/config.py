"""User-tunable simulator parameters.

Every value here is entered by the user before simulation starts (spec: latencies,
station/buffer sizes, cache geometry, register contents). Parameter names and
defaults are the contract between the GUI controls and the engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field

EXECUTION_UNITS = ("add", "mul", "int", "load", "store", "branch")
# The spec asks for the latency of EACH instruction type, so a latency can also be
# given per opcode; it wins over its unit's value (e.g. mul=10 but DIV.D=40).
OPCODE_LATENCIES = ("ADD.D", "SUB.D", "MUL.D", "DIV.D", "ADDI", "SUBI")
STATION_POOLS = ("add", "mul", "int", "load", "store")
# Only one architecture is active at a time (course note 3.3).
ARCHITECTURES = ("tomasulo", "pipeline")
MEMORY_FILLS = ("double", "integer")


@dataclass(slots=True)
class Config:
    latencies: dict[str, int] = field(
        default_factory=lambda: {
            "add": 2, "mul": 4, "int": 1, "load": 2, "store": 2, "branch": 1,
        }
    )
    stations: dict[str, int] = field(
        default_factory=lambda: {"add": 3, "mul": 2, "int": 2, "load": 3, "store": 3}
    )
    cache_size: int = 1024
    block_size: int = 16
    cache_hit_latency: int = 1
    cache_miss_penalty: int = 10
    cache_write_policy: str = "write-through, write-allocate"
    memory_size: int = 4096
    memory_ports: int = 2
    in_order: bool = False
    architecture: str = "tomasulo"
    memory_fill: str = "double"
    fp_registers: int = 32
    int_registers: int = 32
    fp_initial_values: dict[str, float] = field(default_factory=dict)
    int_initial_values: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, value in self.latencies.items():
            if name not in EXECUTION_UNITS and name not in OPCODE_LATENCIES:
                raise ValueError(f"Unknown execution unit {name!r}")
            _require_int(f"latency for {name!r}", value, minimum=1)
        for name, value in self.stations.items():
            if name not in STATION_POOLS:
                raise ValueError(f"Unknown station pool {name!r}")
            _require_int(f"size of {name!r} stations", value, minimum=0)

        _require_int("cache size", self.cache_size, minimum=1)
        _require_int("block size", self.block_size, minimum=1)
        if self.cache_size % self.block_size:
            raise ValueError("Cache size must be a multiple of the block size")
        _require_int("cache hit latency", self.cache_hit_latency, minimum=1)
        _require_int("cache miss penalty", self.cache_miss_penalty, minimum=0)
        _require_int("memory size", self.memory_size, minimum=self.block_size)
        _require_int("memory ports", self.memory_ports, minimum=1)
        if self.memory_ports > 2:
            raise ValueError("memory_ports must be 1 or 2")
        if not isinstance(self.cache_write_policy, str) or not self.cache_write_policy.strip():
            raise ValueError("cache_write_policy must be a non-empty string")
        _require_int("FP register count", self.fp_registers, minimum=1)
        _require_int("integer register count", self.int_registers, minimum=1)
        if not isinstance(self.in_order, bool):
            raise ValueError("in_order must be a boolean")
        if self.architecture not in ARCHITECTURES:
            raise ValueError(f"architecture must be one of {ARCHITECTURES}")
        if self.memory_fill not in MEMORY_FILLS:
            raise ValueError(f"memory_fill must be one of {MEMORY_FILLS}")

        _validate_initial_values("F", self.fp_initial_values, self.fp_registers, float)
        _validate_initial_values("R", self.int_initial_values, self.int_registers, int)

    @property
    def cache_blocks(self) -> int:
        """Fully associative cache: every block fits anywhere, so count is size/blocksize."""
        return self.cache_size // self.block_size

    def execution_latencies(self) -> dict[str, int]:
        """Latencies keyed the way the execution unit expects them (per unit)."""
        return {
            name: self.latencies[name]
            for name in ("add", "mul", "int")
            if name in self.latencies
        }

    def latency_of(self, opcode: str, unit: str) -> int | None:
        """Latency of one instruction: its own opcode entry ("DIV.D") wins over its unit's."""
        opcode = opcode.strip().upper()
        if opcode in self.latencies:
            return self.latencies[opcode]
        return self.latencies.get(unit)

    def branch_latency(self) -> int | None:
        """Branches run in the integer stations but have their own latency."""
        return self.latencies.get("branch")

    def load_buffers(self) -> int:
        return self.stations.get("load", 0)

    def store_buffers(self) -> int:
        return self.stations.get("store", 0)

    def station_counts(self) -> dict[str, int]:
        """Station counts keyed the way the issue stage expects them."""
        return {
            name: self.stations[name]
            for name in ("add", "mul", "int")
            if name in self.stations
        }


def _require_int(label: str, value: object, *, minimum: int) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{label} must be an integer >= {minimum}, got {value!r}")


def _validate_initial_values(
    prefix: str, values: dict[str, float | int], count: int, kind: type
) -> None:
    if not isinstance(values, dict):
        raise ValueError(f"{prefix} initial values must be a dictionary")
    for name, value in values.items():
        key = str(name).upper()
        if not key.startswith(prefix) or not key[1:].isdigit():
            raise ValueError(f"Invalid register name {name!r}")
        if int(key[1:]) >= count:
            raise ValueError(f"Register {name!r} is outside the {count}-register file")
        if kind is int:
            if type(value) is not int:
                raise ValueError(f"Initial value of {name!r} must be an integer")
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Initial value of {name!r} must be a number")

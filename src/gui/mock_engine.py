"""Canned snapshots, so the views can be built and demoed without loading a file.

The snapshots come from one real run of a short loop, which keeps them valid:
every cycle has full stations, buffers, cache and register data.
"""

from __future__ import annotations

from src.engine import Config, Snapshot, TomasuloEngine
from src.issue.issue_stage import Instruction

DEMO_PROGRAM = [
    Instruction("ADDI", "R1", "R0", immediate=0),
    Instruction("ADDI", "R2", "R0", immediate=3),
    Instruction("L.D", "F2", "R1", immediate=0),      # LOOP
    Instruction("MUL.D", "F4", "F2", "F0"),
    Instruction("S.D", "F4", "R1", immediate=0),
    Instruction("ADDI", "R1", "R1", immediate=8),
    Instruction("ADDI", "R3", "R3", immediate=1),
    Instruction("BNE", None, "R3", "R2", immediate=8),
]


def demo_config() -> Config:
    return Config(memory_size=128, cache_size=32, block_size=8)


class MockEngine:
    """Loops through a recorded run; last snapshot repeats once the run halts."""

    def __init__(self) -> None:
        self.snapshots: list[Snapshot] = _record(demo_config(), DEMO_PROGRAM)
        self.index = 0

    def step(self) -> Snapshot:
        snapshot = self.snapshot()
        self.index += 1
        return snapshot

    def snapshot(self) -> Snapshot:
        return self.snapshots[min(self.index, len(self.snapshots) - 1)]

    def reset(self) -> None:
        self.index = 0


def _record(config: Config, program: list[Instruction]) -> list[Snapshot]:
    engine = TomasuloEngine(config)
    engine.load_program(program)
    snapshots = [engine.snapshot()]
    while not engine.halted:
        snapshots.append(engine.step())
    return snapshots

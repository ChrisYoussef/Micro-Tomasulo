"""Immutable per-cycle view of the machine, the only thing the GUI reads."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Snapshot:
    cycle: int
    pc: int
    halted: bool
    note: str
    queue: tuple[dict[str, object], ...]
    stations: tuple[dict[str, object], ...]
    load_buffer: tuple[dict[str, object], ...]
    store_buffer: tuple[dict[str, object], ...]
    registers: dict[str, dict[str, object]]
    cache: dict[str, object]
    predictor: tuple[dict[str, object], ...]
    stats: dict[str, object]
    memory: tuple[int, ...] = ()
    mode: str = "tomasulo"
    broadcast: dict[str, object] | None = None

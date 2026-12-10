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
    # Fetched, not yet issued, oldest first: {"pc", "opcode", "text", "fetched"}.
    fetch_queue: tuple[dict[str, object], ...] = ()
    flushed: int = 0  # instructions dropped from the fetch queue by branches so far
    # Regular pipeline only: one row per fetched instruction,
    # {"sequence", "pc", "iteration", "text", "cells": {cycle: "IF"/"ID"/.../"s"}, "flushed"}.
    pipeline: tuple[dict[str, object], ...] = ()
    # Tomasulo: why the next instruction could not issue this cycle ("" = it issued
    # or the queue is empty), e.g. "address clash with Store1 (address 8)".
    issue_wait: str = ""

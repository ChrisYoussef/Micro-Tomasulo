"""Broadcast a result and update registers WAW-safely (Youssef).

When the CDB winner broadcasts ``(tag, value)``:

1. Every station / buffer waiting on ``tag`` grabs the value (done by each owner:
   ``IssueStage.receive_broadcast``, ``MemoryUnit.snoop_cdb``, ...).
2. The register file is written ONLY if the register still waits for ``tag``.
   Example (WAW in a loop): F0 first waits for Load1, then iteration 2 renames it
   to Load2. When Load1 broadcasts, F0 is NOT written, because F0 now belongs to
   Load2. Stations that were waiting on Load1 still get the value.
3. R0 is always 0, so a write to R0 is ignored.

This module also answers "who is grabbing this value right now?", which the
engine needs for the timing rule: a value grabbed from the CDB in cycle t can be
used to start executing in cycle t+1, not in t (the CDB takes a cycle).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from src.issue.issue_stage import RegisterFile

ZERO_REGISTER = "R0"


def write_register(
    destination: str,
    tag: str,
    value: object,
    fp_registers: RegisterFile,
    int_registers: RegisterFile,
) -> bool:
    """Write ``value`` into ``destination`` if it still waits for ``tag``.

    Returns True if the register was written.
    """
    destination = (destination or "").upper()
    if not destination or destination == ZERO_REGISTER:
        # R0 tefdal 0 dayman
        return False
    registers = fp_registers if destination.startswith("F") else int_registers
    # write_if_current bey3mel el WAW check: law el register ba2a mestanny 7ad tany
    # (instruction a7das), mabyektebsh 3aleih
    return registers.write_if_current(destination, tag, value)


def grabbers(
    tag: str,
    stations: Iterable[object],
    station_sequence: Mapping[str, int],
    memory_entries: Iterable[object] = (),
) -> set[int]:
    """Issue sequence numbers of everything about to grab ``tag`` from the CDB.

    ``stations`` are reservation stations (they wait in ``tag1`` / ``tag2``),
    ``memory_entries`` are load/store buffer entries (they wait in ``q_base`` /
    ``q_value``). Call this BEFORE broadcasting: after the grab the tags are cleared.
    """
    waiting: set[int] = set()
    for station in stations:
        if (
            getattr(station, "busy", False)
            and tag in (station.tag1, station.tag2)
            and station.name in station_sequence
        ):
            waiting.add(station_sequence[station.name])
    for entry in memory_entries:
        if entry.busy and tag in (entry.q_base, getattr(entry, "q_value", None)):
            waiting.add(entry.inst_id)
    return waiting

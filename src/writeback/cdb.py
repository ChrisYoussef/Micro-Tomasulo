"""Single CDB, oldest issue order wins arbitration (Youssef).

Every cycle the engine collects everything that finished and wants the bus:
ALU results from the reservation stations and loads that finished reading the
cache. Only ONE of them can broadcast per cycle (there is one Common Data Bus).

Rule: the oldest instruction (smallest issue sequence number) wins.
Why oldest first:
* no starvation: every waiting result eventually becomes the oldest one;
* it follows program order, so it is easy to explain and to check by hand;
* it matches the course solution (Practice Assignment 7: M1, issued first,
  beats A2 in cycle 8; A2 beats A3 in cycle 9).

The losers keep their result and stay busy; they try again next cycle.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Candidate:
    """One finished instruction that wants to use the CDB this cycle."""

    sequence: int  # issue order: 0 = first instruction issued
    tag: str  # station / buffer name, e.g. "MUL1" or "Load2"
    value: object
    destination: str  # register to write, e.g. "F0" ("" if none)
    pc: int
    is_load: bool = False


def arbitrate(candidates: Iterable[Candidate]) -> tuple[Candidate | None, list[Candidate]]:
    """Pick the CDB winner for this cycle.

    Returns ``(winner, losers)``. ``winner`` is ``None`` when nobody wants the bus.
    """
    # el a2dam (as8ar sequence) yeksab; el ba2y yestanno el cycle elly ba3daha
    ordered = sorted(candidates, key=lambda candidate: candidate.sequence)
    if not ordered:
        return None, []
    return ordered[0], ordered[1:]

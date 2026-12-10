"""Address-clash detection for the load and store buffers.

Memory is byte addressed and accesses have different widths (LW = 4 bytes,
LD / L.D = 8 bytes), so two accesses clash when their byte ranges
``[address, address + size)`` overlap, not only when the start addresses match.

Two checks, as in Lecture 13 (Part 2, slides 32-34):

1. At issue (``issue_clash``): the address unit computes the effective address in
   program order, so a load/store issues only once its base register is ready.
   Then the A field of the active buffer entries is checked: a load against every
   store, a store against every store and every load that has not read yet. On a
   clash the instruction is NOT issued to its buffer; issue stalls (in order) and
   retries next cycle.

2. Before the cache access (``can_execute``), a safety net with the same rules.
   Because of check 1 it no longer finds clashes in normal runs, but it still
   guarantees the ordering, and ``make_memory_gate`` adds the branch rule.

Rules of check 2, before a buffer entry starts its cache access:

* A load waits while any OLDER store is still in the store buffer and either
  overlaps it or has not computed its address yet (RAW through memory).
* A store waits while any OLDER store overlaps it or has an unknown address
  (WAW through memory), and while any OLDER load overlaps it or has an unknown
  address and has not finished reading yet (WAR through memory).

An unknown address is treated as a clash: we cannot prove the accesses are
independent until the address is known. "Older" means a smaller ``inst_id``
(the engine's issue sequence number).

``can_execute`` matches the ``can_execute_fn(entry, load_buffers, store_buffers)``
hook of ``MemoryUnit.step_execute``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from src.memory.load_store_buffers import BufferState
from src.memory.memory import BYTE_SIZES

from .recovery import RecoveryManager


def _byte_range(entry: Any) -> tuple[int, int] | None:
    if entry.address is None:
        return None
    return entry.address, entry.address + BYTE_SIZES[entry.data_type]


def _may_clash(entry: Any, other: Any) -> bool:
    mine, theirs = _byte_range(entry), _byte_range(other)
    if mine is None or theirs is None:
        return True
    return mine[0] < theirs[1] and theirs[0] < mine[1]


def _older(entry: Any, other: Any) -> bool:
    return other is not entry and other.busy and other.inst_id < entry.inst_id


def _entry_range(entry: Any) -> tuple[int, int] | None:
    """Byte range of a buffer entry; an entry with a ready base that has not run
    its address step yet still has a known address (base + offset)."""
    if entry.address is not None:
        return _byte_range(entry)
    if entry.q_base is None and entry.v_base is not None:
        start = int(entry.v_base) + entry.offset
        return start, start + BYTE_SIZES[entry.data_type]
    return None


def issue_clash(
    is_load: bool,
    address: int,
    data_type: Any,
    load_buffers: Sequence[Any],
    store_buffers: Sequence[Any],
) -> Any | None:
    """Check 1: the buffer entry a new load/store clashes with, or None.

    Every busy entry is older than the instruction being issued (issue is in
    order). A load is checked against the stores (RAW); a store against the
    stores (WAW) and the loads that have not read their value yet (WAR).
    """
    mine = (address, address + BYTE_SIZES[data_type])
    others = [*store_buffers]
    if not is_load:
        others += [load for load in load_buffers if load.state != BufferState.DONE]
    for other in others:
        # inst_id None = an empty seat (the engine holds a seat freed this cycle as
        # busy until next cycle, but it carries no access any more)
        if not other.busy or other.inst_id is None:
            continue
        theirs = _entry_range(other)
        if theirs is None or (mine[0] < theirs[1] and theirs[0] < mine[1]):
            return other
    return None


def can_execute(entry: Any, load_buffers: Sequence[Any], store_buffers: Sequence[Any]) -> bool:
    """True if ``entry`` may start its memory access this cycle."""
    is_store = any(item is entry for item in store_buffers)

    for store in store_buffers:
        if _older(entry, store) and _may_clash(entry, store):
            return False

    if is_store:
        for load in load_buffers:
            if (
                _older(entry, load)
                and load.state != BufferState.DONE  # already read its value
                and _may_clash(entry, load)
            ):
                return False
    return True


def make_memory_gate(
    recovery: RecoveryManager,
) -> Callable[[Any, Sequence[Any], Sequence[Any]], bool]:
    """Clash check plus "no memory access behind an unresolved branch"."""

    def gate(entry: Any, load_buffers: Sequence[Any], store_buffers: Sequence[Any]) -> bool:
        if recovery.is_speculative(entry.inst_id):
            return False
        return can_execute(entry, load_buffers, store_buffers)

    return gate

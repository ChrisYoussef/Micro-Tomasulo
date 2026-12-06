"""Address-clash detection for the load and store buffers.

Memory is byte addressed and accesses have different widths (LW = 4 bytes,
LD / L.D = 8 bytes), so two accesses clash when their byte ranges
``[address, address + size)`` overlap, not only when the start addresses match.

Rules, checked before a buffer entry starts its cache access:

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

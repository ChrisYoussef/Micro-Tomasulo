"""The fixed per-cycle stage order used by the engine.

Writeback goes first so a result produced last cycle is visible to this cycle's
issue; fetch goes last so a branch resolved this cycle redirects the PC before
the next instruction is fetched.
"""

from __future__ import annotations

from enum import StrEnum


class Stage(StrEnum):
    WRITEBACK = "writeback"
    EXECUTE = "execute"
    MEMORY = "memory"
    BRANCH = "branch"
    ISSUE = "issue"
    FETCH = "fetch"
    STATS = "stats"


STAGE_ORDER: tuple[Stage, ...] = (
    Stage.WRITEBACK,
    Stage.EXECUTE,
    Stage.MEMORY,
    Stage.BRANCH,
    Stage.ISSUE,
    Stage.FETCH,
    Stage.STATS,
)

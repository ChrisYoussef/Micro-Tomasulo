"""2-bit saturating-counter branch predictor.

Each entry is a counter from 0 to 3:

    0 strongly not taken   1 weakly not taken   2 weakly taken   3 strongly taken

A branch predicts "taken" when its counter is 2 or 3. When the branch resolves,
the counter moves one step toward the real outcome and saturates at 0 and 3, so a
loop branch needs two wrong guesses in a row before its prediction flips.

PCs are byte addresses (the engine numbers instruction ``i`` as ``pc = 4 * i``),
so the table index is ``(pc // 4) % entries``.
"""

from __future__ import annotations

STATE_NAMES = (
    "strongly not taken",
    "weakly not taken",
    "weakly taken",
    "strongly taken",
)
INSTRUCTION_BYTES = 4


class TwoBitPredictor:
    def __init__(self, entries: int = 64, initial_state: int = 1) -> None:
        if type(entries) is not int or entries < 1:
            raise ValueError("Predictor entries must be an integer >= 1")
        if type(initial_state) is not int or not 0 <= initial_state <= 3:
            raise ValueError("Initial predictor state must be an integer from 0 to 3")
        self.entries = entries
        self.counters = [initial_state] * entries

    def index(self, pc: int) -> int:
        if type(pc) is not int or pc < 0:
            raise ValueError(f"Branch PC must be a non-negative integer, got {pc!r}")
        return (pc // INSTRUCTION_BYTES) % self.entries

    def predict(self, pc: int) -> bool:
        """True means "predict taken"."""
        return self.counters[self.index(pc)] >= 2

    def update(self, pc: int, taken: bool) -> None:
        slot = self.index(pc)
        if taken:
            self.counters[slot] = min(3, self.counters[slot] + 1)
        else:
            self.counters[slot] = max(0, self.counters[slot] - 1)

    def snapshot(self) -> tuple[dict[str, object], ...]:
        return tuple(
            {
                "index": slot,
                "counter": counter,
                "state": STATE_NAMES[counter],
                "prediction": "taken" if counter >= 2 else "not taken",
            }
            for slot, counter in enumerate(self.counters)
        )

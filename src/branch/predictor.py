"""2-bit saturating-counter branch predictor.

The test programs contain a single branch, so there is no pattern history table:
one pair of prediction bits is read and updated directly. The bits start at 11.

    00 strongly not taken   01 weakly not taken   10 weakly taken   11 strongly taken

A branch is predicted taken when the bits are 10 or 11. When it resolves, the
counter moves one step toward the real outcome and saturates at 00 and 11 (the
standard 2-bit state diagram), so a loop branch survives one loop exit before
its prediction flips.
"""

from __future__ import annotations

STATE_NAMES = (
    "strongly not taken",
    "weakly not taken",
    "weakly taken",
    "strongly taken",
)
INITIAL_STATE = 0b11
INSTRUCTION_BYTES = 4


class TwoBitPredictor:
    def __init__(self, initial_state: int = INITIAL_STATE) -> None:
        if type(initial_state) is not int or not 0 <= initial_state <= 3:
            raise ValueError("Initial predictor state must be an integer from 0 to 3")
        self.counter = initial_state

    @property
    def bits(self) -> str:
        return format(self.counter, "02b")

    def predict(self) -> bool:
        """True means "predict taken"."""
        return self.counter >= 2

    def update(self, taken: bool) -> None:
        if taken:
            self.counter = min(3, self.counter + 1)
        else:
            self.counter = max(0, self.counter - 1)

    def snapshot(self) -> tuple[dict[str, object], ...]:
        return (
            {
                "index": 0,  # one entry: no pattern history table
                "bits": self.bits,
                "counter": self.counter,
                "state": STATE_NAMES[self.counter],
                "prediction": "taken" if self.predict() else "not taken",
            },
        )

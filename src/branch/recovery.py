"""Branch outcome handling: speculation tracking, checkpoints and mispredict flush.

Approach ("follow the prediction, but never execute past an unresolved branch"):

1. When a branch issues, fetch continues at the *predicted* PC and a checkpoint of
   both register files (values + status tags) is saved.
2. Instructions younger than any unresolved branch may issue (they appear in the
   stations and rename registers) but may NOT start executing or touch memory.
3. Correct prediction: the checkpoint is dropped and the younger instructions run.
4. Misprediction: every station/buffer entry younger than the branch is cleared,
   the register files are restored from the checkpoint, and fetch is redirected.

Because wrong-path work never executes, every CDB broadcast that happens while a
checkpoint exists comes from an instruction *older* than the branch. Such a
broadcast may be refused by ``RegisterFile.write_if_current`` when a wrong-path
instruction has already renamed the register, so each broadcast is also applied
to every checkpoint. The checkpoint therefore always shows what the register file
would look like had the wrong-path instructions never issued.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

from src.issue.issue_stage import Operand, RegisterFile


class Flushable(Protocol):
    def flush_after(self, branch_inst_id: int) -> None: ...


@dataclass(slots=True)
class _RegisterCheckpoint:
    values: dict[str, Operand]
    status: dict[str, str | None]

    @classmethod
    def take(cls, registers: RegisterFile) -> _RegisterCheckpoint:
        return cls(dict(registers.values), dict(registers.status))

    def apply_broadcast(self, tag: str, value: Operand) -> None:
        for name, producer in self.status.items():
            if producer == tag:
                self.values[name] = value
                self.status[name] = None

    def restore_into(self, registers: RegisterFile) -> None:
        registers.values.clear()
        registers.values.update(self.values)
        registers.status.clear()
        registers.status.update(self.status)


@dataclass(slots=True)
class _Checkpoint:
    branch_sequence: int
    fp: _RegisterCheckpoint
    integer: _RegisterCheckpoint


# One flushable item: (issue sequence, display name, function that frees it).
FlushEntry = tuple[int, str, Callable[[], None]]


class RecoveryManager:
    def __init__(self, fp_registers: RegisterFile, int_registers: RegisterFile) -> None:
        self.fp_registers = fp_registers
        self.int_registers = int_registers
        self._checkpoints: list[_Checkpoint] = []  # oldest branch first

    # --- branch lifecycle -------------------------------------------------

    def on_branch_issue(self, branch_sequence: int) -> None:
        if self._checkpoints and branch_sequence <= self._checkpoints[-1].branch_sequence:
            raise ValueError("Branches must be registered in issue order")
        self._checkpoints.append(
            _Checkpoint(
                branch_sequence,
                _RegisterCheckpoint.take(self.fp_registers),
                _RegisterCheckpoint.take(self.int_registers),
            )
        )

    def unresolved_branches(self) -> list[int]:
        return [checkpoint.branch_sequence for checkpoint in self._checkpoints]

    def is_speculative(self, sequence: int) -> bool:
        """True if an older branch is still unresolved, so this work must wait."""
        return bool(self._checkpoints) and self._checkpoints[0].branch_sequence < sequence

    def on_broadcast(self, tag: str, value: Operand) -> None:
        for checkpoint in self._checkpoints:
            checkpoint.fp.apply_broadcast(tag, value)
            checkpoint.integer.apply_broadcast(tag, value)

    def confirm(self, branch_sequence: int) -> None:
        """Prediction was right: the younger instructions are no longer speculative."""
        self._checkpoints = [
            checkpoint
            for checkpoint in self._checkpoints
            if checkpoint.branch_sequence != branch_sequence
        ]

    def flush(
        self,
        branch_sequence: int,
        entries: Iterable[FlushEntry],
        memory: Flushable | None = None,
    ) -> list[str]:
        """Prediction was wrong: squash everything younger than the branch.

        Clears every entry whose sequence is greater than the branch's, calls
        ``memory.flush_after`` for the load/store buffers, restores both register
        files from the branch's checkpoint and drops that checkpoint along with
        those of any younger branches. Returns the names of the cleared entries.
        """
        position = next(
            (
                index
                for index, checkpoint in enumerate(self._checkpoints)
                if checkpoint.branch_sequence == branch_sequence
            ),
            None,
        )
        if position is None:
            raise ValueError(f"No unresolved branch with sequence {branch_sequence}")

        flushed: list[str] = []
        for sequence, name, clear in entries:
            if sequence > branch_sequence:
                clear()
                flushed.append(name)
        if memory is not None:
            memory.flush_after(branch_sequence)

        checkpoint = self._checkpoints[position]
        checkpoint.fp.restore_into(self.fp_registers)
        checkpoint.integer.restore_into(self.int_registers)
        del self._checkpoints[position:]
        return flushed

"""Instruction memory and the in-order instruction queue.

PCs are byte addresses (instruction ``i`` lives at ``4 * i``), matching the parser
and the branch unit. Only data accesses go through the cache; instruction fetch
never misses (spec: "only consider misses for the data").

Typical use by an engine, once per cycle::

    queue = FetchQueue(program, capacity=4)
    queue.fill()                 # fetch stage: top the queue up in program order
    head = queue.peek()          # issue stage: look at the oldest instruction
    if issued:
        queue.pop()
    queue.redirect(target_pc)    # predicted-taken branch or mispredict: flush + jump
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace

from src.issue.issue_stage import Instruction

INSTRUCTION_BYTES = 4


class InstructionMemory:
    """Read-only program storage addressed by byte PC."""

    def __init__(self, program: Sequence[Instruction]) -> None:
        if isinstance(program, (str, bytes)):
            raise TypeError("Pass parsed Instructions, not assembly text")
        instructions = list(program)
        for index, instruction in enumerate(instructions):
            if not isinstance(instruction, Instruction):
                raise TypeError(f"Item {index} is {type(instruction).__name__}, not Instruction")
        # Re-number so pc always equals 4 * index, whatever the caller passed in.
        self._instructions = tuple(
            replace(instruction, pc=index * INSTRUCTION_BYTES)
            for index, instruction in enumerate(instructions)
        )

    def __len__(self) -> int:
        return len(self._instructions)

    def __iter__(self):
        return iter(self._instructions)

    @property
    def end_pc(self) -> int:
        """First byte address past the last instruction."""
        return len(self._instructions) * INSTRUCTION_BYTES

    def contains(self, pc: int) -> bool:
        return _valid_pc(pc) and pc < self.end_pc

    def instruction_at(self, pc: int) -> Instruction | None:
        """The instruction at ``pc``, or ``None`` past the end of the program."""
        if not _valid_pc(pc):
            raise ValueError(f"PC must be a non-negative multiple of 4, got {pc!r}")
        index = pc // INSTRUCTION_BYTES
        return self._instructions[index] if index < len(self._instructions) else None


@dataclass(frozen=True, slots=True)
class QueueEntry:
    instruction: Instruction
    fetch_cycle: int | None = None

    @property
    def pc(self) -> int:
        return self.instruction.pc


class FetchQueue:
    """Fetches instructions in program order into a bounded FIFO.

    ``capacity=None`` means unbounded. Fetching stops at the end of the program;
    a ``redirect`` (branch) flushes everything fetched after the branch.
    """

    def __init__(
        self,
        program: Sequence[Instruction] | InstructionMemory,
        capacity: int | None = 4,
        *,
        start_pc: int = 0,
    ) -> None:
        if capacity is not None and (type(capacity) is not int or capacity < 1):
            raise ValueError("Queue capacity must be a positive integer or None")
        self.memory = program if isinstance(program, InstructionMemory) else InstructionMemory(program)
        self.capacity = capacity
        self._start_pc = start_pc
        self.reset()

    def reset(self) -> None:
        if not _valid_pc(self._start_pc):
            raise ValueError(f"Start PC must be a non-negative multiple of 4, got {self._start_pc!r}")
        self.pc = self._start_pc
        self._entries: deque[QueueEntry] = deque()
        self.flushed = 0

    # --- fetch side ---------------------------------------------------------

    @property
    def full(self) -> bool:
        return self.capacity is not None and len(self._entries) >= self.capacity

    @property
    def fetch_done(self) -> bool:
        """No more instructions to fetch on the current path."""
        return not self.memory.contains(self.pc)

    def fetch(self, cycle: int | None = None) -> Instruction | None:
        """Fetch one instruction at ``pc`` into the queue and advance ``pc`` by 4."""
        if self.full or self.fetch_done:
            return None
        instruction = self.memory.instruction_at(self.pc)
        assert instruction is not None
        self._entries.append(QueueEntry(instruction, cycle))
        self.pc += INSTRUCTION_BYTES
        return instruction

    def fill(self, cycle: int | None = None) -> int:
        """Fetch until the queue is full or the program ends; returns how many."""
        count = 0
        while self.fetch(cycle) is not None:
            count += 1
        return count

    def redirect(self, pc: int) -> int:
        """Flush every queued instruction and continue fetching at ``pc``.

        Returns the number of flushed instructions. Redirecting past the end of
        the program is allowed: it means "fall off the end" (no more fetches).
        """
        if not _valid_pc(pc):
            raise ValueError(f"Branch target must be a non-negative multiple of 4, got {pc!r}")
        if pc > self.memory.end_pc:
            raise ValueError(f"Branch target {pc} is outside the program (0-{self.memory.end_pc})")
        dropped = len(self._entries)
        self._entries.clear()
        self.flushed += dropped
        self.pc = pc
        return dropped

    # --- issue side ---------------------------------------------------------

    def peek(self) -> Instruction | None:
        return self._entries[0].instruction if self._entries else None

    def pop(self) -> Instruction:
        if not self._entries:
            raise IndexError("pop from an empty instruction queue")
        return self._entries.popleft().instruction

    @property
    def empty(self) -> bool:
        return not self._entries

    @property
    def done(self) -> bool:
        """Nothing queued and nothing left to fetch."""
        return self.empty and self.fetch_done

    def __len__(self) -> int:
        return len(self._entries)

    def snapshot(self) -> tuple[dict[str, object], ...]:
        return tuple(
            {"pc": entry.pc, "opcode": entry.instruction.opcode, "fetched": entry.fetch_cycle}
            for entry in self._entries
        )


def _valid_pc(pc: object) -> bool:
    return type(pc) is int and pc >= 0 and pc % INSTRUCTION_BYTES == 0

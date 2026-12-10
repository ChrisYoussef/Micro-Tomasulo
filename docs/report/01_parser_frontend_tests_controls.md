## Parser, fetch queue, test programs and GUI controls (Person 1)

### Assembly format

`src/parser/parser.py` turns a text file into `list[Instruction]`. It accepts the
lecture format:

```
ADDI R1, R0, #0
LOOP:
L.D  F0, 0(R1)
MUL.D F2, F0, F4
BNE  R1, R2, LOOP
```

| Instruction | Encoded as `Instruction(opcode, destination, source1, source2, immediate, pc)` |
|---|---|
| `ADD.D/SUB.D/MUL.D/DIV.D Fd, Fs, Ft` | `(op, Fd, Fs, Ft, None)` |
| `ADDI/SUBI Rd, Rs, #imm` | `(op, Rd, Rs, None, imm)`, `imm` is an `int` |
| `L.D Ft, off(Rs)` (also `LD`, `LW` into R registers) | `(op, Ft, Rs, None, off)` |
| `S.D Ft, off(Rs)` (also `SD`, `SW` from R registers) | `(op, Ft, Rs, None, off)`: destination holds the value to store |
| `BNE/BEQ Rs, Rt, LABEL` | `(op, None, Rs, Rt, target)`: absolute byte PC of the label |

* **PCs are byte addresses.** Instruction *i* is at `4·i`; a label is the PC of the
  instruction after it. Instructions are never cached (spec: data misses only).
* **Two passes.** Pass 1 strips comments, records labels and splits each line
  into opcode and operands. Pass 2 builds the instructions, so a branch may
  jump forwards to a label defined later.
* **Accepted spellings.** Immediates `#8`, `8`, `#-4`, `#0x10`; memory operands
  `8(R1)`, `-8(R1)`, `(R1)`; labels alone on a line or before an instruction;
  comments with `;`, `//` or `#`. A `#` followed by a digit or sign is an
  immediate, any other `#` starts a comment. Case and spacing do not matter;
  `ZERO` is accepted as `R0`.
* **Errors** raise `ParseError` with the line number and the offending line, for
  example `line 2: undefined label LOOPP`. The checks cover unknown opcodes
  (single precision gets a hint, since the spec drops `.S`), wrong register bank
  (`ADD.D R1, …`), out-of-range registers, operand count, non-integer immediates,
  malformed `off(Rs)`, and duplicate or reserved label names.

### Fetch queue

`src/frontend/fetch_queue.py` provides `InstructionMemory.instruction_at(pc)` and a
bounded FIFO `FetchQueue` with `fetch()/fill()` (in program order), `peek()/pop()`
(issue side) and `redirect(pc)`. The redirect flushes everything fetched after a
branch and continues at the target, which is what a predicted-taken branch or a
mispredict needs.

### Test programs and hand calculations

`run_tests.py` parses each program in `programs/`, runs it, and compares the
timing with the values below. `tests/test_programs.py` runs the same checks
under pytest. Default configuration: add/sub 2, mul/div 4, int 1, branch 1;
cache hit 1, miss penalty 10, 16-byte blocks.

How the cycles were counted: each cycle runs writeback → execute → memory →
branch → issue → fetch. An instruction issued in cycle *c* with ready operands
starts in *c+1*. An operation of latency *L* that starts in *s* ends in *s+L−1*
and writes back in *s+L*. A waiting station captures a broadcast in cycle *t* and
starts in *t+1* (the CDB takes a cycle, as in the course's Practice Assignment 7),
and a station freed in cycle *t* takes a new instruction in *t+1*. There is one CDB,
and the oldest instruction wins it.

**RAW** (`raw_hazard.asm`, F2=2, F3=3, F5=5, F7=7, F9=9): 9 cycles

| # | Instruction | Issue | Execute | Write | Why |
|---|---|---|---|---|---|
| 1 | ADD.D F1, F2, F3 | 1 | 2–3 | 4 | |
| 2 | SUB.D F4, F1, F5 | 2 | 5–6 | 7 | waits for F1 (Q = ADD1), grabs it in 4 |
| 3 | MUL.D F6, F1, F7 | 3 | 5–8 | 9 | waits for F1, grabs it in 4 |
| 4 | ADD.D F8, F1, F9 | 4 | 5–6 | 8 | issued after F1 was written: no wait; CDB conflict in 7: the older SUB wins |

**WAR** (`war_hazard.asm`, F2=2, F3=3, F5=5, F6=6, F7=7): 9 cycles. F4 = 11 shows
that #2 kept the old F5.

| # | Instruction | Issue | Execute | Write | Why |
|---|---|---|---|---|---|
| 1 | MUL.D F1, F2, F3 | 1 | 2–5 | 6 | |
| 2 | ADD.D F4, F1, F5 | 2 | 7–8 | 9 | copied F5 = 5 at issue; grabs F1 in 6 |
| 3 | SUB.D F5, F6, F7 | 3 | 4–5 | 7 | CDB conflict in 6: the older MUL wins |

**WAW** (`waw_hazard.asm`, F2=2, F3=3, F4=4, F5=5, F7=7): 8 cycles. F1 = 9, not 6.

| # | Instruction | Issue | Execute | Write | Why |
|---|---|---|---|---|---|
| 1 | MUL.D F1, F2, F3 | 1 | 2–5 | 6 | F1 no longer points at MUL1: not written |
| 2 | ADD.D F1, F4, F5 | 2 | 3–4 | 5 | |
| 3 | ADD.D F6, F1, F7 | 3 | 6–7 | 8 | gets 9 from ADD's broadcast in 5 |

**Spec loop** (`spec_loop.asm`, the example from the project description): 4
iterations, **52 cycles**, 1 mispredict (the loop exit; the bits go 11 → 10), and
R1 = 32. Key events: the first `L.D` misses on block 0 and executes in cycles 4–14.
Its `S.D` writes the same address, so it is **not issued** in cycles 6–13 (address
clash with Load1, Lecture 13 slide 33) and issues in 14, once the load has read.
The same happens in iteration 3 (miss on block 16, cycles 27–35). In cycles 23 and
45 the `L.D` waits at issue for R1 (the address is computed in program order
before issue). The final `BNE` resolves not-taken in cycle 47, the `L.D` already
issued down the wrong path is flushed, and the last store writes in cycle 52. Per-instruction rows are not checked here, because this table matches
rows by PC and a loop executes each PC several times (the engine itself keeps one
row per issued instruction, with its iteration number).

### GUI controls

* **Config panel** (`src/gui/controls/config_panel.py`): architecture (Tomasulo or
  Regular pipeline),
  latency per instruction type, every station and buffer size, cache size, block
  size, hit latency, miss penalty, initial memory values, and both register files
  (R0 is fixed at 0).
  Errors are listed under the form as you type. The panel catches cache or memory
  sizes that are not a whole number of blocks, block sizes that are not a power
  of two or are larger than the cache, and register values that are not numbers.
  `check_program()` also rejects a configuration that has 0 stations of a kind
  the program needs.
* **Toolbar** (`run_controls.py`): Step (Space), Run, Pause, Run to end, Reset,
  speed in ms/cycle. Buttons are enabled only when they make sense.
* **Load program** parses the file and shows syntax errors with the line number.
  It keeps the previous program if the new one fails to parse.

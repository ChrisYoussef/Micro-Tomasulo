# CSEN 702 Microprocessors, Winter 2026: Tomasulo simulator project report

Team: see `team_info.txt`.

## Contents

1. Overview
2. Parser, fetch queue, test programs and GUI controls (Person 1)
3. Issue stage, reservation stations, register files and execution
4. Common Data Bus and writeback
5. Memory, data cache and load/store buffers
6. Branches, mispredict recovery and memory ordering
7. Engine loop, snapshot, statistics and GUI
8. Regular pipeline (no out-of-order execution)
9. Testing

## Overview

### Goal

The simulator takes a MIPS program in the lecture assembly format, loaded from a
text file, and shows its execution **cycle by cycle**. At every step it shows
the instruction queue, the reservation stations and load/store buffers, both
register files, the data cache, memory, the branch predictor and the timing
table. Two architectures are implemented, and only one is active at a time
(course note 3.3):

* **Tomasulo**: out-of-order execution with reservation stations, register
  renaming and one Common Data Bus.
* **Regular pipeline**: the in-order 5-stage pipeline (IF, ID, EX, MEM, WB)
  with forwarding. This is the "no out-of-order execution" case from the spec.

The architecture is a setting in the GUI. Changing it and pressing **Apply
configuration** restarts the loaded program on the other machine.

### How to run

```bash
pip install -r requirements.txt   # PySide6, pytest
python -m src.gui.main            # the simulator window
python -m pytest                  # all unit and integration tests
python run_tests.py --verbose     # the programs against hand-calculated timing
```

### Code structure

```
src/
├── parser/      assembly text -> list[Instruction], with line-numbered errors
├── frontend/    instruction memory and fetch queue (byte PCs)
├── issue/       Tomasulo issue stage, reservation stations, register files
├── execute/     latency countdown and arithmetic of the FP / integer units
├── writeback/   CDB arbitration (oldest first) and WAW-safe register writes
├── memory/      byte-addressed memory, data cache, load/store buffers
├── branch/      2-bit predictor, branch unit, mispredict recovery, address clashes
├── engine/      Tomasulo main loop, Config, Snapshot, statistics
├── pipeline/    the regular in-order 5-stage pipeline
└── gui/         window, configuration panel, toolbar, read-only views, report export
programs/        test programs (.asm)
tests/           unit and integration tests (pytest)
run_tests.py     programs vs hand-calculated cycle counts
```

The engines never touch the GUI. After every cycle an engine produces an
immutable `Snapshot` (`src/engine/snapshot.py`), and every GUI panel only reads
that snapshot. `create_engine(config)` returns the Tomasulo engine or the regular
pipeline, depending on `config.architecture`. Both expose the same interface:
`load_program`, `step`, `run`, `reset` and `snapshot`.

### One Tomasulo cycle

Every call to `step()` is one clock cycle, and its stages always run in this
order:

1. **Writeback**: one result is broadcast on the CDB (the oldest wins).
2. **Execute**: ready stations count down their latency.
3. **Memory**: the load/store buffers access the cache (at most two at a time,
   checked for address clashes).
4. **Branch**: branches are resolved, the predictor is updated, and the
   instructions after a mispredicted branch are flushed.
5. **Issue**: the instruction at the head of the queue gets a station or
   buffer.
6. **Fetch**: the fetch queue is refilled, following the prediction.

Timing rules (course Practice Assignment 7): an instruction issued in cycle *c*
starts executing in *c+1* at the earliest. A value taken from the CDB in cycle
*t* can be used in *t+1*, and a station freed in cycle *t* can be reused in
*t+1*.

### User inputs (spec list)

| Spec input | Where |
|---|---|
| Execution latency of each instruction type | Machine tab: FP add/sub, FP multiply, FP divide, integer, branch |
| Size of each reservation station and buffer | Machine tab: add, mul, integer stations; load and store buffers |
| Total cache size, block size | Machine tab, Cache group |
| Cache hit latency, miss penalty | Machine tab, Cache group |
| Register values | Initial registers tab (FP and integer files; R0 is fixed at 0) |
| Architecture | Machine tab: Tomasulo or Regular pipeline |

### Course notes checklist

| Note | How it is met | Section |
|---|---|---|
| Regular pipeline: timing table like Tutorial 2, register files, cache, memory shown | Pipeline timing tab (IF/ID/EX/MEM/WB, `s` = stall), plus the Registers and Memory & cache tabs | Regular pipeline |
| Forwarding; all FP ops, DIV.D included, pipelined | Full forwarding; pipelined adder, multiplier and divider | Regular pipeline |
| Structural hazard detection hardware | Stage slots, cache port and register write port are checked every cycle | Regular pipeline |
| Address conflicts as in Lecture 13, Part 2 | `can_execute` RAW/WAR/WAW rules on the load/store buffers | Branches and memory ordering |
| Two memory operations at once | `memory_ports = 2` in the memory unit | Memory and cache |
| Integer ops and branches in the integer reservation stations | One `INT` pool for ADDI, SUBI, BNE, BEQ | Issue and execute; Branches |
| Memory filled with random values 1 to 10 | Every 8-byte slot holds a value 1..10 (double or integer) | Memory and cache |
| Cache empty at the start | All lines invalid at cycle 0 | Memory and cache |
| One architecture active at a time | `create_engine` builds only the selected one | Overview |
| 2-bit counter, bits start at 11, no PHT, standard state diagram | `TwoBitPredictor` | Branches |
| Cache write policy, explained | Write-through + write-allocate | Memory and cache |
| Double precision only | `.S` opcodes rejected with a hint | Parser |
| A miss costs hit latency + miss penalty | `DataCache.begin_access` | Memory and cache |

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
iterations, **48 cycles**, 1 mispredict (the loop exit; the bits go 11 → 10), and
R1 = 32. Key events: the first `L.D` misses on block 0 and takes cycles 4–14. The
third-iteration `MUL.D` cannot issue in cycles 16–20 because both mul stations are
busy. The final `BNE` resolves not-taken in cycle 34. The last store writes in
cycle 48. Per-instruction rows are not checked here, because this table matches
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

## Issue stage, reservation stations, register files and execution

Files: `src/issue/issue_stage.py` and `src/execute/alu.py`.
Tests: `tests/test_issue_execute.py`.

### Register files

There are two separate register files, as the spec requires: `F0..F31` for
floating point and `R0..R31` for integers. Each `RegisterFile` has two
dictionaries:

* `values`: the architectural value of each register.
* `status` (the Qi field): the tag of the station or buffer that will produce
  the next value, or `None` when the value is ready.

`R0` is always 0. A write to R0 is ignored and R0 is never renamed. The GUI's
**Initial registers** tab sets the starting values.

### Reservation stations

The spec allows new reservation station types for integer instructions, so
there are three pools, each sized by the user:

| Pool | Names | Instructions |
|---|---|---|
| add | `ADD1..ADDn` | ADD.D, SUB.D |
| mul | `MUL1..MULn` | MUL.D, DIV.D |
| int | `INT1..INTn` | ADDI, SUBI, BNE, BEQ |

All integer instructions, branches included, use the integer stations (course
note 2.3). Each station holds the fields from the lecture: `busy`, `op`, `Vj/Vk`
(values), `Qj/Qk` (producer tags), the destination register, and the remaining
execution cycles.

### Issue (one instruction per cycle, in program order)

1. The head of the fetch queue is decoded, and a **free station of the right
   pool** is chosen. If none is free, the instruction stays at the head and a
   stall is counted (structural hazard).
2. **Operands are read.** If a source's `status` is `None`, its value is copied
   into `Vj/Vk`. Otherwise its producer's tag is copied into `Qj/Qk`. For
   ADDI/SUBI the immediate is the second operand.
3. **The destination is renamed.** `status[dest]` is set to the new station's
   tag. This removes WAR and WAW hazards. A later reader waits for the newest
   producer, and an older producer can no longer overwrite the register (see
   the writeback section).

Loads and stores go to the load/store buffers (memory section), and branches go
to the integer stations through the branch unit (branch section).

### Execution

`ExecutionUnit.step` starts every station whose operands are ready and counts
down its latency. A latency is looked up per opcode first and then per unit, so
DIV.D can be slower than MUL.D. An operation of latency *L* that starts in cycle
*s* finishes at the end of *s+L−1* and asks for the CDB in *s+L*. Stations are
independent, so several of the same type can execute at the same time.
Instructions that wait behind an unresolved branch are not started (branch
section).

Arithmetic: ADD.D/ADDI add, SUB.D/SUBI subtract, MUL.D multiplies, DIV.D
divides. Dividing by zero stops the simulation with a message instead of
crashing.

### How the three hazards are handled

* **RAW**: the reader waits in its station until the producer's tag appears on
  the CDB.
* **WAR**: removed by renaming. The reader copied the old value, or the old
  producer's tag, at issue (`war_hazard.asm`: F4 = 11 proves ADD.D kept the old
  F5).
* **WAW**: removed by renaming. Only the newest producer writes the register
  (`waw_hazard.asm`: F1 = 9, not 6).

## Common Data Bus and writeback

Files: `src/writeback/cdb.py`, `src/writeback/writeback.py`, and
`_writeback_stage` in `src/engine/engine.py`.
Tests: `tests/test_engine.py` and the hazard programs in `run_tests.py`.

### One bus, oldest first

There is **one CDB**, so only one result can be broadcast per cycle. Every
cycle, the engine collects all finished ALU results and every load that has
finished reading the cache. If more than one wants the bus (the spec: "when two
instructions wish to publish their result on the bus in the same cycle"):

* **The oldest instruction wins**: the one with the smallest issue sequence
  number.
* The others keep their result, stay busy, and try again next cycle. The
  conflict is counted in the statistics (`cdb_conflicts`).

Why oldest first:

* It follows program order, so a younger instruction never delays an older one
  that other instructions may be waiting for.
* Nothing waits forever: a waiting result eventually becomes the oldest.
* It matches the course solution (Practice Assignment 7, where M1, issued first,
  beats A2 in cycle 8).

Examples from the test programs:

* `raw_hazard.asm`, cycle 7: SUB.D and the fourth ADD.D both finish, and SUB.D
  (older) writes first.
* `war_hazard.asm`, cycle 6: MUL.D wins over SUB.D, which writes in cycle 7.

### What a broadcast does

When the winner broadcasts `(tag, value)`:

1. Every busy reservation station and store buffer waiting on `tag` copies the
   value (`Qj/Qk` → `Vj/Vk`). It may start executing in the **next** cycle,
   because the CDB takes a cycle (course timing rule).
2. The register file is written **only if the register still waits for this
   tag** (`write_if_current`). If a younger instruction has renamed the register
   in the meantime (a WAW case), the register is left alone. The stations that
   were waiting for the old tag still get the value.
3. Every saved branch checkpoint is updated too (branch section), so a later
   flush restores the correct values.
4. The producer's station or buffer is freed and can be reused next cycle.

Stores and branches never use the CDB: a store writes the cache, and a branch
only redirects fetch.

## Memory, data cache and load/store buffers

Files: `src/memory/memory.py`, `src/memory/data_cache.py` and
`src/memory/load_store_buffers.py`.
Tests: `tests/test_engine.py`, `tests/test_memory_ordering.py` and
`tests/test_pipeline.py`.

### Memory: addressing and initial values

* Memory is a **byte-addressed** array of bytes (spec note: "an array of bytes
  where each element is 8 bits"). Its size is set by the user (default 4096).
* Values are stored **little endian**. `LW/SW` move 4 bytes (32-bit integer),
  `LD/SD` 8 bytes (64-bit integer), and `L.D/S.D` 8 bytes (IEEE double).
* Effective address = base register + offset, for example `0(R1)`. An address
  outside memory stops the run with a message.
* **Initial state (course note 3.1):** before a run, every aligned 8-byte slot
  (addresses 0, 8, 16, …) holds a random **value from 1 to 10**. Filling single
  bytes with 1..10 would make an 8-byte `L.D` read a meaningless number such as
  1.5e-284, so the value is written in the format the program loads. The GUI
  setting "Initial memory values" picks **doubles** (1.0–10.0, for `L.D`) or
  **integers** (1–10, for `LD`; little endian, so `LW` at the slot address reads
  the same value). The Memory panel shows each row as bytes and also as a double
  and as an integer.

### Data cache: placement and lookup

* **Fully associative** (allowed by the spec). The cache has
  `cache size / block size` lines, and any block can go in any line.
* An address splits into `block number = address // block size` (the tag) and
  `offset = address % block size`. A lookup compares the tag with every valid
  line.
* An access that crosses a block boundary (for example an 8-byte `L.D` at
  address 12 with 16-byte blocks) needs both blocks. It is a hit only if both
  are present.
* **Replacement: LRU.** When every line is valid, the least recently used line
  is replaced.
* **Initial state (course note 3.2):** every line is invalid, so the first access
  to each block is a **compulsory miss**.
* Only data accesses use the cache. Instructions are never cached, as the spec
  says.

### Timing: hit and miss (course note 3.7)

When a buffer entry starts its access, `begin_access` checks the cache:

* **Hit:** the access takes `hit latency` cycles.
* **Miss:** it takes `hit latency + miss penalty` cycles, and the block is
  loaded into the cache.

The hit or miss is **counted at that moment**, so the counters always match the
latency that was charged. Suppose an access starts while an earlier miss is
still loading the same block (only possible when two memory operations touch the
same block at once, which the course notes say to assume does not happen). That
access is charged as a miss and counted as one.

### Write policy (course note 3.5): write-through + write-allocate

* **Write hit:** the cache line *and* memory are updated (write-through).
* **Write miss:** the block is first loaded into the cache (write-allocate), then
  written as on a hit.

Why: write-through keeps memory always equal to the cache, so the Memory panel
is always correct, and a replaced line never needs to be written back. This
means no dirty bits and no extra write-back delay to explain or show.
Write-allocate makes a store followed by a load of the same data (the pattern of
the spec loop) hit in the cache. Every store is charged the same latency as a
load: hit latency, plus the miss penalty on a miss.

### Load and store buffers (Tomasulo)

* `Load1..n` and `Store1..n` are sized by the user. When a load or store issues,
  it takes a free buffer, or stalls if none is free. It records its base
  register value (or the tag of its producer), and a store also records its
  data value or tag. A load renames its destination register like any other
  instruction.
* A buffer moves through the states WAITING_ADDR (the base register is not ready
  yet), WAITING_MEM (the address is computed), EXECUTING (accessing the cache),
  and DONE.
* **Two memory operations at once (course note 2.2):** up to `memory_ports = 2`
  entries can be in EXECUTING at the same time. The oldest waiting entries start
  first.
* Before an entry starts, the address-clash check decides whether it may go
  (branch and memory-ordering section).
* A finished load broadcasts its value on the CDB. A finished store has already
  written the cache and is freed.

## Branches, mispredict recovery and memory ordering

Code: `src/branch/` — `predictor.py`, `branch_unit.py`, `recovery.py`, `memory_ordering.py`.
Wired into `src/engine/engine.py` (`_branch_stage`, `_issue_branch`, `_fetch_stage`).
Tests: `tests/test_branch.py`, `tests/test_branch_engine.py`, `tests/test_memory_ordering.py`.

### 1. Branch format

The parser produces `Instruction("BNE", None, "R1", "R2", immediate=<target PC>)`.
PCs are byte addresses: instruction `i` is at `pc = 4 * i`, so a label on the third
instruction is target `8`. Supported branches: `BNE` (taken if `R1 != R2`) and
`BEQ` (taken if `R1 == R2`). Branches use integer registers only.

### 2. 2-bit predictor

The test programs have a single branch (with one integer instruction before it
that maintains the loop index), so there is no pattern history table. One pair
of prediction bits is read and updated directly, and **the bits start at 11**.

| Bits | Meaning | Prediction |
|---|---|---|
| 00 | strongly not taken | not taken |
| 01 | weakly not taken | not taken |
| 10 | weakly taken | taken |
| 11 | strongly taken | taken |

On resolution the bits move one step toward the real outcome (taken: +1,
not taken: −1) and saturate at 00 and 11 (the standard 2-bit state diagram).
For a loop, every iteration is predicted taken correctly, and only the loop exit
is mispredicted (11 → 10). The GUI shows the bits in `snapshot.predictor`.

### 3. Branch execution (integer reservation stations)

All integer instructions, branches included, are handled by the **integer
reservation stations** (`INT1..INTn`, the same pool as ADDI/SUBI). A branch takes
a free `INT` station at issue (or stalls if none is free), reads its two
integer operands or waits for their tags on the CDB, then counts down the
`branch` latency and compares. A branch has no destination, so the ALU skips it
and it never uses the CDB or competes for it. Its station is freed as soon as
it resolves.

### 4. Our approach to the outcome: follow the prediction, don't execute past it

1. **Issue.** When a branch issues, fetch continues at the predicted PC
   (target if predicted taken, next instruction otherwise), and a **checkpoint**
   of both register files (values + status/rename tags) is saved.
2. **Speculative instructions wait.** Instructions younger than an unresolved
   branch may issue: they are visible in the stations and they rename their
   destination registers. But they may **not start executing**, and their loads
   and stores may not access the cache. Only the oldest unresolved branch may
   execute, so branches resolve in program order.
3. **Correct prediction.** The checkpoint is dropped and the waiting
   instructions start executing on the next cycle.
4. **Misprediction (flush).** Every reservation station and load/store buffer
   entry issued after the branch is cleared (by issue sequence number). The
   register files are restored from the checkpoint, and the PC is set to the
   correct next instruction. The correct path starts issuing in the same cycle,
   because the branch stage runs before issue.

Why: the spec requires flushing wrongly issued instructions, so they must be
issued in the first place. Stalling fetch would leave nothing to flush. But we
have no reorder buffer, so a wrong-path instruction that executed and wrote the
CDB would corrupt registers or memory. Blocking execution means a flush only has
to undo *issue*: free stations and buffers, and restore the rename table. That
is the "no speculation" the spec asks for.

In in-order mode nothing issues while any station is busy, so no wrong-path
instruction is ever issued. A mispredict there just redirects the PC.

#### Keeping the checkpoint correct

Example (branch predicted taken, but not taken, so the wrong path is the target):

```
ADD.D F1, F2, F3     ; ADD1, older than the branch
BNE   R1, R1, L      ; mispredicted
L: SUB.D F1, F4, F5  ; ADD2, wrong path
```

| Cycle | Event | F1 status | F1 value |
|---|---|---|---|
| 1 | ADD.D issues | ADD1 | old |
| 2 | BNE issues; checkpoint = "F1 waits for ADD1" | ADD1 | old |
| 3 | SUB.D (wrong path) issues and renames F1 | ADD2 | old |
| 7 | ADD1 broadcasts 5.0; the register file ignores it (F1 says ADD2) | ADD2 | old |
| 8 | BNE resolves: mispredict, flush | ? | ? |

A frozen checkpoint would put back "F1 waits for ADD1". ADD1 is already gone, so
F1 would wait forever. To prevent that, **every CDB broadcast is also applied to
every checkpoint**: in cycle 7 the checkpoint becomes "F1 = 5.0, ready", and the
flush in cycle 8 restores exactly that. Because wrong-path instructions never
execute, every broadcast while a checkpoint exists comes from an instruction
older than the branch. So the checkpoint always equals the state the machine
would have reached had the wrong path never issued.
(Test: `test_older_result_survives_flush_of_wrong_path_rename`.)

### 5. Address clash detection

Memory is byte addressed, so two accesses clash when their byte ranges
`[address, address + size)` overlap (`LW`/`SW` = 4 bytes, `LD`/`SD`/`L.D`/`S.D` = 8
bytes). Before a load/store buffer entry starts its cache access,
`MemoryUnit.step_execute` asks `can_execute` (or `make_memory_gate`, which also
blocks entries behind an unresolved branch):

| Entry | Must wait while an **older** … | Hazard |
|---|---|---|
| Load | store is still buffered and overlaps it or has no address yet | RAW |
| Store | store overlaps it or has no address yet | WAW |
| Store | load overlaps it or has no address yet, and has not finished reading | WAR |

"Older" = smaller issue sequence number (`inst_id`). Unknown addresses count as
clashes, because independence cannot be proven until the address is computed.
Loads never block other loads.

How this follows Lecture 13, Part 2 (slides 26–34):

* Slides 27–29 name the three hazards: load → store swapped = WAR, store → load
  swapped = RAW, store → store swapped = WAW. These are the three rows above.
* Slide 30: a load must wait for uncompleted earlier stores with the same
  effective address. Slide 31: a store must wait for uncompleted earlier loads
  and stores with the same effective address. These are exactly our rules.
  "Uncompleted" = a store still in the store buffer, or a load that has not
  read its value yet.
* Slides 32–34: after an entry computes its effective address, the A fields of
  the active stores (for a load), or of the active loads and stores (for a
  store), are checked. On a match the entry does not go to memory yet. Our
  check runs at the same point: address known, before the cache access starts.
* Slide 32 also computes effective addresses in program order, so an older
  access's address is always known when a younger one is checked. We get the
  same guarantee by treating an older entry with no address yet as a clash.
* "Same effective address" is checked as overlapping byte ranges. For two
  8-byte accesses at the same address, as in the slide 26 example (all four
  accesses at address 20), this is the same as an address match. It also
  catches partial overlaps such as `S.D` at 16 and `LW` at 20.


### 6. Integration in the engine

* The issue sequence number is used everywhere an age is compared: the branch's
  `sequence`, the stations' issue order, and the load/store buffers' `inst_id`
  (`flush_after` and the clash check).
* The memory unit asks `make_memory_gate(recovery)` before every cache access,
  so clash checks and the "not behind an unresolved branch" rule are applied in
  one place.
* Branches have their own `branch` latency but no station pool of their own.
  The `int` station count covers ADDI, SUBI, BNE and BEQ together.
* A flushed instruction keeps its row in the timing table, marked flushed. A
  branch records issue and execute, but no write-back (it never uses the CDB).
* The regular pipeline uses the same `TwoBitPredictor` (Regular pipeline
  section).

## Engine loop, snapshot, statistics and GUI

Files: `src/engine/engine.py`, `config.py`, `snapshot.py`, `stats.py`, and
`src/gui/`.
Tests: `tests/test_engine.py` and `tests/test_gui_controls.py`.

### Engine

`TomasuloEngine.step()` runs exactly one clock cycle, with its stages in a fixed
order (writeback → execute → memory → branch → issue → fetch, see the overview).
Stages that happen "at the same time" in hardware therefore always produce the
same, explainable result. `run()` steps until the machine is empty, with a
100 000-cycle safety limit. The run halts when the fetch queue has nothing left
and no station or buffer is busy.

An error in the simulated program, such as an address outside memory or a
division by zero, stops the run with a note shown in the GUI instead of
crashing the window.

### Config

`Config` holds every user setting and validates it: latencies (per unit, or per
opcode such as `DIV.D`), station and buffer sizes, cache size and block size
(the cache size must be a multiple of the block size), hit latency, miss
penalty, memory size, memory ports (1 or 2), architecture, the initial memory
values, and the initial register values.

### Snapshot

After every cycle the active engine returns a frozen `Snapshot` with:

* the cycle number and the PC
* the program (queue) and the fetch queue
* the stations, the load buffers and the store buffers
* both register files with their producer tags
* the cache lines and the hit/miss counters
* the memory bytes
* the predictor bits
* the statistics
* the last CDB broadcast
* for the regular pipeline, the timing table

The GUI only reads snapshots and never the engine, so the views cannot change
the simulation.

### Statistics

There is one row per **dynamic** instruction (each loop iteration gets its own
row, with an iteration number). The row records issue, execution start and end,
and write-back, and whether the instruction was flushed. The totals are cycles,
instructions issued and completed, IPC, stalls, CDB conflicts and mispredicts.

### GUI (PySide6)

* **Left dock, Configuration:** the Machine tab (architecture, latencies,
  stations and buffers, cache, memory, initial memory values) and the Initial
  registers tab. Mistakes are listed in red as you type. **Apply configuration**
  restarts the loaded program with the new settings. **Load program…** opens a
  `.asm` file. **Export report…** saves the configuration, the results and the
  timing table as text.
* **Toolbar:** Step (Space), Run / Pause (animated, adjustable ms per cycle), Run
  to end, Reset. The current cycle, the architecture and the state are shown
  next to the buttons.
* **Tabs (Tomasulo):** *Execution* has the instruction queue with issue,
  execute and write cycles, the reservation stations (Vj/Qj, Vk/Qk, remaining
  cycles, state), the load buffers and the store buffers. *Registers* has both
  files with their producer tags. *Memory & cache* has memory (bytes, plus each
  row as a double and an integer), the cache lines, statistics and the
  predictor. *Timing* has the timing sequence.
* **Tabs (Regular pipeline):** *Pipeline timing* has the Tutorial 2 style table,
  plus *Registers* and *Memory & cache*. Tabs that do not apply to the active
  architecture are hidden.

![Tomasulo, Execution tab at cycle 12 of the spec loop](img/tomasulo_execution.png)

![Tomasulo, Timing tab after the spec loop](img/tomasulo_timing.png)

![Memory and cache after the spec loop](img/memory_cache.png)

## Regular pipeline (no out-of-order execution)

File: `src/pipeline/regular.py`.
Tests: `tests/test_pipeline.py`.

Choose **Regular pipeline** under Architecture and press Apply. The pipeline uses
the same parser, register files, memory, data cache and 2-bit predictor as
Tomasulo, but it has no reservation stations. Instructions move through the
classic stages **in order**.

### Stages and units

| Stage | Meaning in the timing table |
|---|---|
| `IF` | fetch (one instruction per cycle) |
| `ID` | decode and read registers; branches are resolved here |
| `EX` (`EX1..n`) | integer unit: ADDI/SUBI, address of loads and stores (1 cycle), branches |
| `A1..An` | pipelined FP adder (ADD.D, SUB.D), *n* = FP add latency |
| `M1..Mn` | pipelined FP multiplier (MUL.D), *n* = FP multiply latency |
| `DIV1..n` | pipelined FP divider (DIV.D), *n* = FP divide latency |
| `MEM` (`MEM1..k`) | loads and stores access the cache: hit latency, or hit + miss penalty; other instructions pass through |
| `WB` | write the register file |
| `s` | stalled: the instruction stays in the stage it was in |

All FP units are **pipelined**, DIV.D included (course note 1.2): a new
operation may enter each unit every cycle.

### Hazards

* **RAW, with full forwarding (note 1.2).** A result can be used in the cycle
  after it is produced: after the last EX stage for ALU and FP results, and
  after the last MEM cycle for loads. An instruction waits in ID (`s`) until
  its operands will be ready when it enters EX. A store needs its data value
  only when it enters MEM, so the value can come from an instruction that
  finishes just before.
* **Branches** are resolved at the end of ID, so a branch needs its operands
  when it enters ID. Until then it waits in IF. This is the convention of
  Tutorial 2, Exercise 1 C/D.
* **WAW.** FP units of different lengths can finish out of order, so an
  instruction waits in ID while an older instruction with the same destination
  would write after it.
* **WAR** cannot happen: registers are read in order, before any younger
  instruction writes.
* **Structural hazards (note 1.3, "special hardware").** Every cycle the
  pipeline checks the stage slots, the single cache port (a load or store
  waits in EX while an earlier miss is still using MEM), and the single
  register-file write port. When several results want WB in the same cycle
  (Tutorial 2, Exercise 2, cycle 11) the **oldest writes first** and the others
  wait in MEM, the same rule as the Tomasulo CDB. Stores and branches write no
  register, so they do not need the write port.

### Branches and prediction

The 2-bit predictor is the same as in Tomasulo (bits start at 11). The
prediction is made when the branch is fetched, because the target is part of
the instruction, so the next fetch follows the prediction. The branch resolves
at the end of ID and updates the bits.

On a mispredict, the one instruction fetched during that ID cycle is
**flushed** (its row is marked "flushed"), and fetch restarts at the correct
address in the next cycle. A correct prediction costs no cycle.

### Checked against Tutorial 2 (Practice Assignment 2)

**Exercise 1, part D** (forwarding, predict taken, resolve in Decode). With our
opcodes `DSUB R4,R3,R2` becomes `SUBI R4,R2,#8` and `BNEZ R4` becomes
`BNE R4,R0` (same dependencies). The simulator produces exactly the solution's
table:

| Instruction | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| LD R1, 0(R2) | IF | ID | EX | MEM | WB | | | | | | | |
| ADDI R1, R1, #1 | | IF | ID | s | EX | MEM | WB | | | | | |
| SD R1, 0(R2) | | | IF | s | ID | EX | MEM | WB | | | | |
| ADDI R2, R2, #4 | | | | | IF | ID | EX | MEM | WB | | | |
| SUBI R4, R2, #8 | | | | | | IF | ID | EX | MEM | WB | | |
| BNE R4, R0, LOOP | | | | | | | IF | s | ID | EX | MEM | WB |
| LD R1, 0(R2) | | | | | | | | | IF | ID | EX | MEM |

**Exercise 2** (pipelined FP units, MUL.D 7 cycles, ADD.D 4 cycles). Cycles
1–10 are identical to the solution (MUL.D `IF ID M1 … M7 MEM`, ADD.D
`IF ID A1 … A4 MEM`, L.D `IF ID EX MEM`). In cycle 11 all three want WB. MUL.D
(oldest) writes in 11, ADD.D waits and writes in 12, and L.D writes in 13.

### The spec example

With the default settings (FP add 2, mul 4, cache hit 1, miss penalty 10,
16-byte blocks) the spec loop takes **70 cycles** in the pipeline, against
**48** with Tomasulo. Both end with R1 = 32 and the same register values, and
both have exactly 1 mispredict (the loop exit, bits 11 → 10). In the pipeline,
each iteration's MUL.D must wait in ID for its L.D (a cache miss stalls the
whole pipeline for 11 cycles). Tomasulo keeps issuing the next instructions
meanwhile. This is the benefit of out-of-order execution.

![Regular pipeline timing for the spec loop](img/pipeline_timing.png)

## Testing

How to run everything:

```bash
python -m pytest                 # 146 unit and integration tests, GUI tests without a window
python run_tests.py --verbose    # bundled programs vs hand-calculated timing tables
```

### Unit and integration tests (all passing)

| File | Tests | What it proves |
|---|---|---|
| `test_parser.py` | 29 | Lecture syntax, labels, immediates, memory operands, every error message with its line number, every bundled program parses and runs |
| `test_fetch_queue.py` | 14 | Byte PCs, bounded FIFO, redirect and flush |
| `test_issue_execute.py` | 20 | Station allocation, operand read and renaming, latencies, arithmetic, R0, structural stalls |
| `test_engine.py` | 25 | Cycle order, the CDB timing rule, oldest-first arbitration, WAW-safe writes, loads/stores through the cache, stats, error notes |
| `test_branch.py` | 14 | 2-bit state diagram from 11, branch unit in the INT stations, checkpoints, flush, the wrong-path rename case |
| `test_branch_engine.py` | 9 | Loops end to end: one mispredict at the exit, correct prediction (no flush), slow branches, one INT station |
| `test_memory_ordering.py` | 10 | RAW/WAR/WAW address clashes, unknown addresses, partial overlap, the Lecture 13 slide 26 example, the branch gate |
| `test_pipeline.py` | 9 | Tutorial 2 Ex. 1D table, Ex. 2 (pipelined FP + write-port conflict), miss = hit + penalty, pipelined DIV.D, WAW, spec loop, memory values 1–10 |
| `test_gui_controls.py` | 12 | Config panel round trip, validation messages, toolbar button states |
| `test_programs.py` | 4 | The programs below match the hand calculations |

### Test programs (`programs/`)

| Program | Shows | Result (Tomasulo, default settings) |
|---|---|---|
| `raw_hazard.asm` | RAW waits on tags; CDB conflict in cycle 7 (older SUB.D wins) | 9 cycles |
| `war_hazard.asm` | WAR removed by renaming (F4 = 11 uses the old F5); CDB conflict in cycle 6 | 9 cycles |
| `waw_hazard.asm` | WAW: the late MUL.D does not overwrite the ADD.D's F1 (F1 = 9) | 8 cycles |
| `spec_loop.asm` | The spec example: loop, cache misses, RAW through memory, exit mispredict | 48 cycles, R1 = 32, 1 mispredict |

The full hand-calculated tables are in the parser and test-programs section. The
same programs run in the regular pipeline: the spec loop takes 70 cycles there
(see the Regular pipeline section).

### Manual checks in the GUI

1. Load `programs/war_hazard.asm`, set F2=2, F3=3, F5=5, F6=6, F7=7, Apply, and
   Run to end. The result is 9 cycles and F4 = 11.
2. Load `programs/spec_loop.asm`. Step through it and watch the
   cache become valid block by block, the CDB broadcasts, the predictor go from
   11 to 10 at the exit, and the flushed L.D after the last BNE.
3. Switch the architecture to Regular pipeline and Apply. The Pipeline timing
   tab shows the IF/ID/EX/MEM/WB table with the stalls.
4. Set the hit latency to 2 and the miss penalty to 5. Each first access to a
   block now takes 7 cycles, and every later access to it takes 2.

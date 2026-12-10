# CSEN 702 Microprocessors, Winter 2026: Tomasulo simulator

Team: see `team_info.txt`. Run with `pip install -r requirements.txt`, then
`python -m src.gui.main`. Tests: `python -m pytest`.

## 1. What we built

A GUI simulator (Python, PySide6) that loads a MIPS program in the lecture
format and executes it **cycle by cycle**. It has two architectures, and only one
runs at a time:

* **Tomasulo** (out of order): reservation stations, register renaming, one CDB.
* **Regular pipeline** (in order): IF, ID, EX, MEM, WB with forwarding.

At every cycle the GUI shows the instruction queue, the reservation stations, the
load/store buffers, both register files, the data cache, memory, the 2-bit
predictor, the timing table and the statistics.

**Supported instructions:** ADD.D, SUB.D, MUL.D, DIV.D, ADDI, SUBI, LW, LD, L.D,
SW, SD, S.D, BNE, BEQ. `.S` instructions are rejected, as the course notes allow.

**User inputs:**

* the latency of each instruction type (FP add/sub, multiply, divide, integer,
  branch)
* the size of every station and buffer
* cache size, block size, hit latency and miss penalty
* initial register values
* the architecture

**Code structure:**

| Folder | Content |
|---|---|
| `parser/` | assembly text → instructions; errors give the line number |
| `frontend/` | instruction memory and fetch queue (byte PCs, 4 bytes per instruction) |
| `issue/` | issue stage, reservation stations, register files |
| `execute/` | latency countdown and arithmetic |
| `writeback/` | CDB arbitration, WAW-safe register writes |
| `memory/` | memory, data cache, load/store buffers |
| `branch/` | 2-bit predictor, branch unit, mispredict recovery, address clashes |
| `engine/` | Tomasulo main loop, configuration, snapshot, statistics |
| `pipeline/` | the regular pipeline |
| `gui/` | window, configuration panel, toolbar, views |

The engines never touch the GUI. After every cycle the active engine produces a
read-only `Snapshot`, and the views only display it.

## 2. Tomasulo

**One cycle** runs these stages in a fixed order:

1. writeback (CDB)
2. execute
3. memory
4. branch
5. issue
6. fetch

The timing rules follow Practice Assignment 7:

* an instruction issued in cycle *c* starts in *c+1* at the earliest
* a value taken from the CDB in cycle *t* is used in *t+1*
* a station freed in *t* is reused in *t+1*

**Issue.** One instruction per cycle, in program order, into a free station of
its type. If there is none, it stalls (structural hazard). The pools are:

| Pool | Instructions |
|---|---|
| ADD | ADD.D, SUB.D |
| MUL | MUL.D, DIV.D |
| INT | ADDI, SUBI and the branches (course note) |
| Load / Store buffers | loads and stores |

Ready operands are copied into Vj/Vk. Missing ones record the producer's tag in
Qj/Qk. The destination register is renamed to the new station, which removes WAR
and WAW hazards.

**Execute.** A station starts when both operands are ready and counts down its
latency. DIV.D can have its own latency.

**CDB: two results in the same cycle.** There is one bus. The **oldest**
instruction (smallest issue number) broadcasts, and the others keep their result
and try again next cycle. We chose this because:

* it follows program order
* nothing waits forever
* it matches Practice Assignment 7

A broadcast wakes every waiting station. The register is written only if it
still waits for that tag, so an older result never overwrites a newer one (WAW).

**Hazards:**

* RAW: wait for the tag on the CDB.
* WAR: removed by renaming (the old value was copied at issue).
* WAW: only the newest producer writes the register.

## 3. Memory and cache

**Memory.** Byte addressed and little endian. LW/SW move 4 bytes; LD/SD and
L.D/S.D move 8. Before a run, every 8-byte slot holds a random value from 1 to
10 (course note), written as a double for L.D or as an integer for LD/LW. This is
chosen in the GUI.

**Cache.**

* Fully associative and **empty at the start**.
* Block number = address ÷ block size; the offset is the remainder. The block
  number is the tag, compared with every line. An access that crosses a block
  needs both blocks.
* Replacement is LRU.
* A hit takes the **hit latency**. A miss takes **hit latency + miss penalty**
  (course note) and loads the block.

**Write policy: write-through + write-allocate.**

* Write-through: memory always equals the cache, so no dirty bits and no
  write-back delay on replacement.
* Write-allocate: a store followed by a load of the same data (as in the spec
  loop) then hits.

**Load/store buffers.**

* A load/store reaches its buffer with its address already computed (see below).
* Up to **two memory operations run at once** (course note), oldest first.
* A load broadcasts its value on the CDB. A store writes the cache and is freed.

**Address clashes (Lecture 13, Part 2, slides 26–34).** As in slides 32–34, the
address unit computes the effective address in program order, *before* the
instruction enters a buffer, so a load/store issues only once its base register
is ready. Then the A field of the active entries is checked:

| New instruction | Not issued while an active … overlaps its address | Hazard |
|---|---|---|
| Load | store in the store buffer | RAW |
| Store | store in the store buffer | WAW |
| Store | load that has not read its value yet | WAR |

On a clash the instruction is **not issued** to its buffer. Issue is in order,
so everything behind it waits too, and it retries every cycle. The instruction
queue shows the reason, e.g. `not issued: address clash with Store1 (address 16)`.
Overlap means the byte ranges overlap, so an 8-byte S.D at 16 clashes with an LW
at 20. Loads never block loads. The same rules are checked again just before the
cache access as a safety net (`can_execute`), together with the rule that nothing
behind an unresolved branch accesses memory.

## 4. Branches

**Predictor.** One 2-bit saturating counter, with no history table (the test
code has only one branch). The bits **start at 11**. Taken moves the counter up
and not taken moves it down, saturating at 00 and 11; 10 and 11 predict taken.
In a loop only the exit is mispredicted (11 → 10).

**Execution.** Branches use the **integer reservation stations**. A branch waits
for R1/R2 like any instruction, counts down the branch latency and compares the
values. It never uses the CDB.

**Our approach: follow the prediction, but do not execute past it.**

1. **At issue:** fetch continues at the predicted address, and a checkpoint of
   both register files (values and rename tags) is saved.
2. **While unresolved:** instructions after an unresolved branch may issue (they
   appear in the stations and rename registers), but they may not execute or
   access memory. Only the oldest branch executes.
3. **Correct prediction:** the checkpoint is dropped and the waiting
   instructions run.
4. **Mispredict:** every station and buffer issued after the branch is
   **flushed**, the registers are restored from the checkpoint, and fetch
   restarts at the correct address in the same cycle.

There is no reorder buffer, so a wrong-path instruction that wrote a register or
memory could not be undone. Blocking execution means a flush only has to undo
issue.

**Keeping the checkpoint correct.** Every CDB broadcast is also applied to the
checkpoints. Example: ADD.D F1 issues before the branch, and a wrong-path SUB.D
F1 renames F1. The ADD.D then finishes, and the register file ignores its value
because F1 now waits for the SUB.D. The checkpoint takes the value, so after the
flush F1 holds the ADD.D's result instead of waiting forever. This is safe
because wrong-path instructions never broadcast.

## 5. Regular pipeline

**Stages.**

* `IF`, then `ID`.
* `EX`: integer operations, address calculation, branches.
* Pipelined FP units, so a new operation can enter every cycle, DIV.D included:
  `A1..An` (add/sub), `M1..Mn` (multiply), `DIV1..n` (divide).
* `MEM`: loads and stores use the cache (hit, or hit + penalty); other
  instructions pass through.
* `WB`.
* `s` in the table marks a stall.

**Forwarding.** A result is usable the cycle after the last EX stage, or after
the last MEM cycle for loads. An instruction waits in ID until its operands will
be ready. A store needs its data only when it enters MEM.

**Branches.** Predicted at fetch with the same 2-bit counter and resolved at the
end of ID, so a branch waits in IF for its operands. On a mispredict, the one
wrongly fetched instruction is flushed.

**Other hazards.**

* WAW: an instruction waits in ID while an older one with the same destination
  would write after it.
* WAR cannot happen.
* Structural hazards are detected every cycle: stage slots, one cache port, one
  register write port. When several results want WB together, the oldest writes
  first and the others wait in MEM.

**Checked against Tutorial 2.** Exercise 1D (forwarding, predict taken, resolve
in ID) is reproduced exactly:

| Instruction | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| LD R1, 0(R2) | IF | ID | EX | MEM | WB | | | | | | | |
| ADDI R1, R1, #1 | | IF | ID | s | EX | MEM | WB | | | | | |
| SD R1, 0(R2) | | | IF | s | ID | EX | MEM | WB | | | | |
| ADDI R2, R2, #4 | | | | | IF | ID | EX | MEM | WB | | | |
| SUBI R4, R2, #8 | | | | | | IF | ID | EX | MEM | WB | | |
| BNE R4, R0, LOOP | | | | | | | IF | s | ID | EX | MEM | WB |
| LD R1, 0(R2) | | | | | | | | | IF | ID | EX | MEM |

Exercise 2 (MUL.D 7 cycles, ADD.D 4) matches cycles 1–10. In cycle 11 three
results want WB: MUL.D writes in 11, ADD.D in 12, L.D in 13.

## 6. Testing

* **147 automated tests (all pass).** They cover the parser, fetch queue,
  issue/execute, engine and CDB, branch predictor and recovery, address clashes,
  the regular pipeline, the GUI controls, and every test program.
* **Test programs** in `programs/`, each with the expected results in
  `programs/README.md`. Results with the GUI's start-up settings:

| Program | Shows | Tomasulo | Pipeline |
|---|---|---|---|
| `raw_hazard` | RAW waits, CDB conflict | 9 cycles | 11 |
| `war_hazard` | WAR removed by renaming (F4 = 11) | 9 | 11 |
| `waw_hazard` | WAW: F1 = 9, not 6 | 8 | 10 |
| `fp_units` | FP units in parallel / pipelined | 9 | 11 |
| `memory_clash` | address clashes RAW / WAR: clashing load not issued | 27 | 30 |
| `branch_mispredict` | mispredict, flush, bits 11 → 10 | 8 | 11 |
| `int_loop` | loop: only the exit is mispredicted | 29 | 31 |
| `spec_loop` | the spec example (R1 = 32) | 69 | 90 |

Both architectures produce the same register and memory values. Tomasulo is
faster because it keeps issuing while a load misses.

![Tomasulo execution view](img/tomasulo_execution.png)

![Regular pipeline timing view](img/pipeline_timing.png)

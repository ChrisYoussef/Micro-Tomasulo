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
**52** with Tomasulo. Both end with R1 = 32 and the same register values, and
both have exactly 1 mispredict (the loop exit, bits 11 → 10). In the pipeline,
each iteration's MUL.D must wait in ID for its L.D (a cache miss stalls the
whole pipeline for 11 cycles). Tomasulo keeps issuing the MUL.D and ADD.D
meanwhile; only the S.D to the same address waits at issue until the L.D has
read (address clash). This is the benefit of out-of-order execution.

![Regular pipeline timing for the spec loop](img/pipeline_timing.png)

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

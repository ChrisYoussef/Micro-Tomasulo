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

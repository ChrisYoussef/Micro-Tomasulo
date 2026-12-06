# Branches and memory ordering (Person 5)

Code: `src/branch/` — `predictor.py`, `branch_unit.py`, `recovery.py`, `memory_ordering.py`.
Wired into `src/engine/engine.py` (`_branch_stage`, `_issue_branch`, `_fetch_stage`).
Tests: `tests/test_branch.py`, `tests/test_branch_engine.py`, `tests/test_memory_ordering.py`.

## 1. Branch format

The parser produces `Instruction("BNE", None, "R1", "R2", immediate=<target PC>)`.
PCs are byte addresses: instruction `i` is at `pc = 4 * i`, so a label on the third
instruction is target `8`. Supported branches: `BNE` (taken if `R1 != R2`) and
`BEQ` (taken if `R1 == R2`). Branches use integer registers only.

## 2. 2-bit predictor

A table of `branch_entries` 2-bit saturating counters (user setting, default 64),
indexed by `(pc / 4) mod branch_entries`, all starting at 1 (weakly not taken).

| Counter | Meaning | Prediction |
|---|---|---|
| 0 | strongly not taken | not taken |
| 1 | weakly not taken | not taken |
| 2 | weakly taken | taken |
| 3 | strongly taken | taken |

On resolution the counter moves one step toward the real outcome (taken: +1,
not taken: −1) and saturates at 0 and 3. A loop branch therefore keeps
predicting "taken" through a single loop exit.

## 3. Branch execution

Branches get their own reservation stations, `BR1..BRn` (user-sized `branch` pool),
because they have no destination register. A branch reads its two integer
operands at issue or waits for their tags on the CDB like any other station,
then counts down the `branch` latency and compares. Branches produce no value,
so they never use the CDB and never compete for it.

## 4. Our approach to the outcome: follow the prediction, don't execute past it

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

### Keeping the checkpoint correct

Example (branch predicted not taken, but taken):

```
ADD.D F1, F2, F3     ; ADD1, older than the branch
BEQ   R0, R0, L      ; mispredicted
SUB.D F1, F4, F5     ; ADD2, wrong path
```

| Cycle | Event | F1 status | F1 value |
|---|---|---|---|
| 1 | ADD.D issues | ADD1 | old |
| 2 | BEQ issues; checkpoint = "F1 waits for ADD1" | ADD1 | old |
| 3 | SUB.D (wrong path) issues and renames F1 | ADD2 | old |
| 7 | ADD1 broadcasts 5.0; the register file ignores it (F1 says ADD2) | ADD2 | old |
| 8 | BEQ resolves: mispredict, flush | ? | ? |

A frozen checkpoint would put back "F1 waits for ADD1". ADD1 is already gone, so
F1 would wait forever. To prevent that, **every CDB broadcast is also applied to
every checkpoint**: in cycle 7 the checkpoint becomes "F1 = 5.0, ready", and the
flush in cycle 8 restores exactly that. Because wrong-path instructions never
execute, every broadcast while a checkpoint exists comes from an instruction
older than the branch. So the checkpoint always equals the state the machine
would have reached had the wrong path never issued.
(Test: `test_older_result_survives_flush_of_wrong_path_rename`.)

## 5. Address clash detection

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

## 6. Integration notes

* The engine's issue sequence number is the branch's `sequence` and must also
  be used as the load/store buffers' `inst_id`, since `flush_after(inst_id)` and
  the clash check compare ages with it.
* When the memory unit is wired into the engine, set `engine.memory_unit` (the
  flush already calls `memory_unit.flush_after`) and pass
  `make_memory_gate(engine.recovery)` as `can_execute_fn`.
* Stats are keyed by PC, so in a loop each iteration overwrites the previous
  one's row. Branches record issue/execute but no write-back.

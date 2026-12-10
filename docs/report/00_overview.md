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
3. **Memory**: the load/store buffers access the cache (at most two at a time).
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
| Address conflicts as in Lecture 13, Part 2 | address computed before issue; a clashing load/store is not issued (`issue_clash`, slides 32–34); `can_execute` re-checks before the cache access | Branches and memory ordering |
| Two memory operations at once | `memory_ports = 2` in the memory unit | Memory and cache |
| Integer ops and branches in the integer reservation stations | One `INT` pool for ADDI, SUBI, BNE, BEQ | Issue and execute; Branches |
| Memory filled with random values 1 to 10 | Every 8-byte slot holds a value 1..10 (double or integer) | Memory and cache |
| Cache empty at the start | All lines invalid at cycle 0 | Memory and cache |
| One architecture active at a time | `create_engine` builds only the selected one | Overview |
| 2-bit counter, bits start at 11, no PHT, standard state diagram | `TwoBitPredictor` | Branches |
| Cache write policy, explained | Write-through + write-allocate | Memory and cache |
| Double precision only | `.S` opcodes rejected with a hint | Parser |
| A miss costs hit latency + miss penalty | `DataCache.begin_access` | Memory and cache |

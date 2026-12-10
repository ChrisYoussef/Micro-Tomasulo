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
| `test_memory_ordering.py` | 18 | RAW/WAR/WAW address clashes, unknown addresses, partial overlap, the Lecture 13 slide 26 example, the branch gate; clash at issue (slides 32–34): a clashing load/store is not issued, the slide 34 example, waiting for the base register |
| `test_pipeline.py` | 9 | Tutorial 2 Ex. 1D table, Ex. 2 (pipelined FP + write-port conflict), miss = hit + penalty, pipelined DIV.D, WAW, spec loop, memory values 1–10 |
| `test_gui_controls.py` | 12 | Config panel round trip, validation messages, toolbar button states |
| `test_programs.py` | 4 | The programs below match the hand calculations |

### Test programs (`programs/`)

| Program | Shows | Result (Tomasulo, default settings) |
|---|---|---|
| `raw_hazard.asm` | RAW waits on tags; CDB conflict in cycle 7 (older SUB.D wins) | 9 cycles |
| `war_hazard.asm` | WAR removed by renaming (F4 = 11 uses the old F5); CDB conflict in cycle 6 | 9 cycles |
| `waw_hazard.asm` | WAW: the late MUL.D does not overwrite the ADD.D's F1 (F1 = 9) | 8 cycles |
| `spec_loop.asm` | The spec example: loop, cache misses, store not issued while its load reads (WAR), exit mispredict | 52 cycles, R1 = 32, 1 mispredict |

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

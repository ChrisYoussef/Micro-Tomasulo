# Tomasulo Simulator

CSEN 702 project: a cycle-by-cycle GUI simulator with two architectures (only one
is active at a time, chosen in the GUI):

- **Tomasulo** (out-of-order): FP add/sub, mul, div and integer reservation
  stations (integer ops and branches use the integer stations), register
  renaming, one Common Data Bus with oldest-first arbitration, load/store buffers
  with address-clash detection (Lecture 13, Part 2), two memory operations in
  parallel.
- **Regular pipeline** (in-order): IF/ID/EX/MEM/WB with full forwarding, pipelined
  FP units (DIV.D included), structural-hazard detection, and a Tutorial 2 style
  timing table.

Shared by both: fully associative data cache (empty at start, a miss costs hit
latency + miss penalty), byte-addressed memory filled with random values 1-10,
separate FP and integer register files, and a 2-bit branch predictor whose bits
start at 11.

The full report is in `docs/report/Report.md`.

## Team Roles

| Person | Module |
|--------|--------|
| 1 | Parser, fetch queue, test programs + `run_tests.py`, GUI controls (config panel, toolbar, Load program), final report |
| 2 | Issue stage, Reservation stations, ALU execution, Register files |
| 3 | CDB, Writeback, Engine main loop, Config, Stats |
| 4 | Memory system, Cache, Load/Store buffers |
| 5 | Branch predictor, Branch unit, Memory ordering, Mispredict recovery |
| 6 | GUI, Integration, Report generation |

## Setup (once)

Needs Python 3.11–3.14. PySide6 has no wheels for Python 3.15 yet, so on a Mac with
Homebrew use `python3.14` explicitly.

```bash
cd Micro-Tomasulo
python3.14 -m venv .venv          # Windows: py -3.14 -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Activate the environment again (`source .venv/bin/activate`) in every new terminal.
Do not commit `.venv/` (it is in `.gitignore`).

## Running

```bash
python -m src.gui.main            # the simulator window
python run_tests.py               # check the programs against hand-calculated cycles
python run_tests.py --verbose     # ... and print each timing table
python run_tests.py raw_hazard    # just one program
python -m pytest                  # every unit test (GUI tests run without a window)
```

## Using the GUI

1. **Load program…** (left panel) and pick a file from `programs/`. Syntax errors
   show the line number, and the previous program stays loaded.
2. Set the parameters in the **Machine** tab (architecture: Tomasulo or Regular
   pipeline, latencies, station/buffer sizes, cache, initial memory values) and the
   **Initial registers** tab. Mistakes are listed in red under the
   form as you type.
3. Press **Apply configuration**: the button shows `*` while edits are unapplied.
4. Use the toolbar: **Step** (or Space) for one cycle, **Run**/**Pause** to animate
   at the chosen ms/cycle, **Run to end**, and **Reset** to return to cycle 0.
5. **Export report…** saves the configuration, statistics and timing table.

In Tomasulo mode the **Execution** tab shows the instruction queue, reservation
stations and load/store buffers, and **Timing** shows issue / execute / write per
instruction. In Regular pipeline mode the **Pipeline timing** tab shows the
IF / ID / EX / MEM / WB table with `s` for stalls. **Registers** and
**Memory & cache** are shown in both.

Quick check against the hand calculations: load `programs/war_hazard.asm`, set
F2=2, F3=3, F5=5, F6=6, F7=7 in **Initial registers**, then Apply and **Run to
end**. The run should take 9 cycles and leave F4 = 11.

## Testing the GUI without a window

```bash
QT_QPA_PLATFORM=offscreen python -m pytest tests/test_gui_controls.py -v
```

## Project Structure

```
src/
├── parser/         # Assembly parser (Person 1)
├── frontend/       # Instruction memory and fetch queue (Person 1)
├── pipeline/       # Regular in-order 5-stage pipeline
├── issue/          # Issue stage, stations, register file (Person 2)
├── execute/        # ALU countdown (Person 2)
├── memory/         # Memory, cache, load/store buffers (Person 4)
├── branch/         # Predictor, branch unit, recovery (Person 5)
├── writeback/      # CDB arbitration, writeback (Person 3)
├── engine/         # Main loop, config, stats (Person 3)
└── gui/            # GUI views, controls, report (Person 6)
tests/              # Unit + integration tests
programs/           # Test assembly programs
```

## Assembly format

Lecture format, one instruction per line (full details in `src/parser/parser.py`):

```
ADDI R1, R0, #0        ; immediates: #8, 8, #-4, #0x10
LOOP:                  ; label alone or before an instruction
L.D  F0, 0(R1)         ; also LD / LW (R regs); offsets: 8(R1), -8(R1), (R1)
MUL.D F2, F0, F4       ; ADD.D SUB.D MUL.D DIV.D
S.D  F2, 0(R1)         ; also SD / SW
ADDI R1, R1, #8        ; ADDI / SUBI
BNE  R1, R2, LOOP      ; BNE / BEQ, target is a label
```

Comments: `;`, `//`, or `#` not followed by a number. PCs are byte addresses
(instruction *i* is at `4*i`). Syntax errors give the line number.

## Configuration

All parameters configurable via `Config` class or GUI:
- Architecture: Tomasulo or Regular pipeline (`architecture`)
- Latencies: FP add/sub, mul, div, integer, branch
- Station/buffer sizes (Tomasulo)
- Cache: size, block size, hit latency, miss penalty (fully associative, LRU,
  write-through + write-allocate)
- Memory size and initial values (`memory_fill`: doubles or integers 1-10)
- Initial register values

## Cycle Order (Tomasulo, fixed)

1. **Writeback** - CDB broadcast, register update
2. **Execute** - Countdown ready stations
3. **Memory** - Step load/store buffers through cache
4. **Branch** - Resolve branches, mispredict recovery
5. **Issue** - Allocate stations, read operands, rename
6. **Fetch** - Advance PC
7. **Stats** - Record timestamps

## Arbitration

Single CDB: the oldest instruction (lowest issue sequence number) wins; the others
keep their result and try again next cycle. In the regular pipeline the one
register-file write port is shared the same way.

## Testing

Each module has unit tests. Integration tests run full programs:
- `spec_loop.asm` - The example loop from the project description
- `raw_hazard.asm` - Read-after-write
- `war_hazard.asm` - Write-after-read
- `waw_hazard.asm` - Write-after-write

Run with `python run_tests.py` (add `--verbose` for the timing tables) to compare
each program with the hand-calculated cycles in `run_tests.py`; the same checks run
under pytest as `tests/test_programs.py`.

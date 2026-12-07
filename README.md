# Tomasulo Simulator

Out-of-order execution simulator implementing Tomasulo's algorithm with:
- FP Add/Sub, Mul/Div, Integer units
- Reservation stations with register renaming
- Common Data Bus (CDB) with arbitration
- Fully associative data cache
- Load/Store buffers with memory ordering
- 2-bit branch predictor with mispredict recovery
- In-order and out-of-order modes
- GUI for visualization (PySide6/Tkinter)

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
2. Set the parameters in the **Machine** tab (mode, latencies, station/buffer sizes,
   cache) and the **Initial registers** tab. Mistakes are listed in red under the
   form as you type.
3. Press **Apply configuration**: the button shows `*` while edits are unapplied.
4. Use the toolbar: **Step** (or Space) for one cycle, **Run**/**Pause** to animate
   at the chosen ms/cycle, **Run to end**, and **Reset** to return to cycle 0.
5. **Export report…** saves the configuration, statistics and timing table.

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
├── core/           # Shared types, CDB, Event bus (Person 3)
├── parser/         # Assembly parser (Person 1)
├── frontend/       # Fetch queue, in-order controller (Person 1)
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
- Latencies: FP add/sub, mul, div, integer
- Station/buffer sizes
- Cache: size, block size, hit/miss latency, replacement policy
- Initial register values
- Branch predictor size
- In-order vs Tomasulo mode

## Cycle Order (Fixed)

1. **Writeback** - CDB broadcast, register update
2. **Execute** - Countdown ready stations
3. **Memory** - Step load/store buffers through cache
4. **Branch** - Resolve branches, mispredict recovery
5. **Issue** - Allocate stations, read operands, rename
6. **Fetch** - Advance PC
7. **Stats** - Record timestamps

## Arbitration

Single CDB: oldest instruction (lowest issue_cycle) wins.

## Testing

Each module has unit tests. Integration tests run full programs:
- `spec_loop.asm` - Matrix multiply inner loop
- `raw_hazard.asm` - Read-after-write
- `war_hazard.asm` - Write-after-read
- `waw_hazard.asm` - Write-after-write

Run with `python run_tests.py` (add `--verbose` for the timing tables) to compare
each program with the hand-calculated cycles in `run_tests.py`; the same checks run
under pytest as `tests/test_programs.py`.
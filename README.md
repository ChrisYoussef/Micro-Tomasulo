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
| 1 | Parser, In-order frontend, Test programs |
| 2 | Issue stage, Reservation stations, ALU execution, Register files |
| 3 | CDB, Writeback, Engine main loop, Config, Stats |
| 4 | Memory system, Cache, Load/Store buffers |
| 5 | Branch predictor, Branch unit, Memory ordering, Mispredict recovery |
| 6 | GUI, Integration, Report generation |

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Run tests
python -m pytest tests/ -v

# Run test programs with cycle verification
python run_tests.py --verbose

# Run GUI
python -m src.gui.main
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

Run with `python run_tests.py` to verify cycle counts.
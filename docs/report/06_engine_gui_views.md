## Engine loop, snapshot, statistics and GUI

Files: `src/engine/engine.py`, `config.py`, `snapshot.py`, `stats.py`, and
`src/gui/`.
Tests: `tests/test_engine.py` and `tests/test_gui_controls.py`.

### Engine

`TomasuloEngine.step()` runs exactly one clock cycle, with its stages in a fixed
order (writeback → execute → memory → branch → issue → fetch, see the overview).
Stages that happen "at the same time" in hardware therefore always produce the
same, explainable result. `run()` steps until the machine is empty, with a
100 000-cycle safety limit. The run halts when the fetch queue has nothing left
and no station or buffer is busy.

An error in the simulated program, such as an address outside memory or a
division by zero, stops the run with a note shown in the GUI instead of
crashing the window.

### Config

`Config` holds every user setting and validates it: latencies (per unit, or per
opcode such as `DIV.D`), station and buffer sizes, cache size and block size
(the cache size must be a multiple of the block size), hit latency, miss
penalty, memory size, memory ports (1 or 2), architecture, the initial memory
values, and the initial register values.

### Snapshot

After every cycle the active engine returns a frozen `Snapshot` with:

* the cycle number and the PC
* the program (queue) and the fetch queue
* the stations, the load buffers and the store buffers
* both register files with their producer tags
* the cache lines and the hit/miss counters
* the memory bytes
* the predictor bits
* the statistics
* the last CDB broadcast
* for the regular pipeline, the timing table

The GUI only reads snapshots and never the engine, so the views cannot change
the simulation.

### Statistics

There is one row per **dynamic** instruction (each loop iteration gets its own
row, with an iteration number). The row records issue, execution start and end,
and write-back, and whether the instruction was flushed. The totals are cycles,
instructions issued and completed, IPC, stalls, CDB conflicts and mispredicts.

### GUI (PySide6)

* **Left dock, Configuration:** the Machine tab (architecture, latencies,
  stations and buffers, cache, memory, initial memory values) and the Initial
  registers tab. Mistakes are listed in red as you type. **Apply configuration**
  restarts the loaded program with the new settings. **Load program…** opens a
  `.asm` file. **Export report…** saves the configuration, the results and the
  timing table as text.
* **Toolbar:** Step (Space), Run / Pause (animated, adjustable ms per cycle), Run
  to end, Reset. The current cycle, the architecture and the state are shown
  next to the buttons.
* **Tabs (Tomasulo):** *Execution* has the instruction queue with issue,
  execute and write cycles, the reservation stations (Vj/Qj, Vk/Qk, remaining
  cycles, state), the load buffers and the store buffers. *Registers* has both
  files with their producer tags. *Memory & cache* has memory (bytes, plus each
  row as a double and an integer), the cache lines, statistics and the
  predictor. *Timing* has the timing sequence.
* **Tabs (Regular pipeline):** *Pipeline timing* has the Tutorial 2 style table,
  plus *Registers* and *Memory & cache*. Tabs that do not apply to the active
  architecture are hidden.

![Tomasulo, Execution tab at cycle 12 of the spec loop](img/tomasulo_execution.png)

![Tomasulo, Timing tab after the spec loop](img/tomasulo_timing.png)

![Memory and cache after the spec loop](img/memory_cache.png)

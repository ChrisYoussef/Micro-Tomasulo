## Common Data Bus and writeback

Files: `src/writeback/cdb.py`, `src/writeback/writeback.py`, and
`_writeback_stage` in `src/engine/engine.py`.
Tests: `tests/test_engine.py` and the hazard programs in `run_tests.py`.

### One bus, oldest first

There is **one CDB**, so only one result can be broadcast per cycle. Every
cycle, the engine collects all finished ALU results and every load that has
finished reading the cache. If more than one wants the bus (the spec: "when two
instructions wish to publish their result on the bus in the same cycle"):

* **The oldest instruction wins**: the one with the smallest issue sequence
  number.
* The others keep their result, stay busy, and try again next cycle. The
  conflict is counted in the statistics (`cdb_conflicts`).

Why oldest first:

* It follows program order, so a younger instruction never delays an older one
  that other instructions may be waiting for.
* Nothing waits forever: a waiting result eventually becomes the oldest.
* It matches the course solution (Practice Assignment 7, where M1, issued first,
  beats A2 in cycle 8).

Examples from the test programs:

* `raw_hazard.asm`, cycle 7: SUB.D and the fourth ADD.D both finish, and SUB.D
  (older) writes first.
* `war_hazard.asm`, cycle 6: MUL.D wins over SUB.D, which writes in cycle 7.

### What a broadcast does

When the winner broadcasts `(tag, value)`:

1. Every busy reservation station and store buffer waiting on `tag` copies the
   value (`Qj/Qk` → `Vj/Vk`). It may start executing in the **next** cycle,
   because the CDB takes a cycle (course timing rule).
2. The register file is written **only if the register still waits for this
   tag** (`write_if_current`). If a younger instruction has renamed the register
   in the meantime (a WAW case), the register is left alone. The stations that
   were waiting for the old tag still get the value.
3. Every saved branch checkpoint is updated too (branch section), so a later
   flush restores the correct values.
4. The producer's station or buffer is freed and can be reused next cycle.

Stores and branches never use the CDB: a store writes the cache, and a branch
only redirects fetch.

# CSEN 702 Microprocessors, Winter 2026: Tomasulo and regular-pipeline simulator

**Project report.** Team members, IDs and tutorial numbers are listed in
`team_info.txt`.

## 1. Overview

We built a GUI simulator in Python (PySide6). It loads a MIPS program from a text
file and runs it **cycle by cycle** on one of two architectures:

* **Tomasulo** (out of order): reservation stations, register renaming, one CDB.
* **Regular pipeline** (in order): IF, ID, EX, MEM, WB with forwarding.

Only one architecture is active at a time. At every cycle the GUI shows the
instruction queue, the reservation stations, the load/store buffers, both register
files, the data cache, memory, the 2-bit predictor, the timing table and the
statistics.

![Figure 1: The simulator running a program in Tomasulo mode. Left: the configuration the
user enters before the run. Right: the state at cycle 7.](img/cdb_conflict_full.png)

### Requirements checklist

| Requirement | Where it is handled |
|---|---|
| Load MIPS code from a text file, show every cycle | Parser (§4), Step / Run / Run to end (§3) |
| Stations, buffers, register files, cache and queue visible | Execution, Registers and Memory & cache tabs (§3) |
| Codes with and without loops, RAW / WAR / WAW | Renaming and tags (§5.1, §5.4), test programs (§10) |
| FP add, sub, mul, div; ADDI, SUBI; LW, LD, L.D, SW, SD, S.D; BNE, BEQ | All supported (§5). `.S` is not needed (only `.D`) |
| User enters the latency of each instruction type | Configuration panel (§3) |
| User picks the size of every station and buffer | Configuration panel (§3) |
| Cache size, block size, hit latency, miss penalty | Configuration panel; cache in §6 |
| Addressing strategy documented | §6.1 |
| Address clashes in Tomasulo | §7 |
| Integer instructions and branches go through Tomasulo's integer stations | §5.1 |
| 2-bit predictor starting at 11, flush on a mispredict, our own approach | §8 |
| Two results want the bus in the same cycle | §5.3 |
| Two memory operations at the same time | §6.4 |
| Registers preloaded or entered by the user | "Initial registers" tab (§3) |
| Regular pipeline with forwarding, pipelined FP units (DIV.D included), timing table | §9 |
| Byte-addressed memory; separate FP and integer register files | §6.1, Registers tab (§3) |
| Memory filled with random values 1 to 10, cache empty at the start | §6.2 |
| Misses only for data accesses, not for instructions | §6.3, §11 |
| Cache write policy explained | §6.3 |
| Architecture can be switched; only one is active at a time | Machine tab (§3) |

## 2. How we developed it

1. **Split the simulator into modules**, one per team member: parser and fetch
   queue, issue and execute, CDB and writeback, memory and cache, branches and
   address clashes, engine and GUI, regular pipeline.
2. **Fixed the interfaces first** (`Instruction`, stations, buffer entries,
   register files, `Snapshot`), so everyone could work at the same time.
3. **Built each module with its own unit tests** in a feature branch, merged into
   `main` through pull requests.
4. **Integrated everything in the engine**, which calls the modules in a fixed
   order every cycle (§4).
5. **Checked against hand-calculated timing tables** and compared both
   architectures' final registers and memory (§10).
6. **Built the GUI last**, on top of the read-only `Snapshot`.

## 3. How to run it

```bash
pip install -r requirements.txt
python -m src.gui.main        # the simulator
python -m pytest              # all automated tests
python run_tests.py           # test programs vs. hand-calculated tables
```

**Input file.** Plain MIPS assembly, one instruction per line, e.g.
`L.D F0, 0(R1)` or `BNE R1, R2, LOOP`. Labels, `;` comments, `#` before
immediates and lower case are accepted. A syntax error opens a dialog with the line number, e.g.
`line 1: L.D address must look like offset(Rs), e.g. 8(R1), got '0(R1'`.

**Steps in the GUI.**

1. **Load program…** and pick the `.asm` file.
2. In the **Machine** tab, choose the architecture and enter the latencies,
   station/buffer sizes, cache size, block size, hit latency, miss penalty and
   how memory is filled (doubles for L.D, or integers for LD/LW).
3. In the **Initial registers** tab, type any register values (e.g. F4 = 2).
4. Press **Apply configuration**. The machine restarts with these settings.
5. Press **Step** for one cycle, **Run** to animate (speed in ms/cycle),
   **Run to end**, or **Reset**.

If a program does something illegal (an address outside memory, DIV.D by zero),
the run stops with a message such as
`Cycle 12: Memory access out of bounds: address=4992, bytes=16, size=4096`,
instead of crashing.

## 4. Code structure

| Folder | Content |
|---|---|
| `src/parser/` | assembly text → `Instruction` objects; errors give the line number |
| `src/frontend/` | instruction memory and fetch queue (byte PCs, 4 bytes per instruction) |
| `src/issue/` | issue stage, reservation stations, FP and integer register files |
| `src/execute/` | latency countdown and the arithmetic |
| `src/writeback/` | CDB arbitration and WAW-safe register writes |
| `src/memory/` | byte-addressed memory, data cache, load/store buffers |
| `src/branch/` | 2-bit predictor, branch unit, mispredict recovery, address clashes |
| `src/engine/` | Tomasulo main loop, configuration, snapshot, statistics |
| `src/pipeline/` | the regular in-order pipeline |
| `src/gui/` | window, configuration panel, toolbar, views |
| `programs/` | test programs with their expected results |
| `tests/` | automated tests |

After every cycle the active engine produces a read-only `Snapshot`; the GUI
only displays it.

**One Tomasulo cycle** runs the same stages in the same order
(`src/engine/engine.py`):

```python
def _advance(self) -> None:
    self.cycle += 1
    self._woken = set()   # sequences that got a value on the CDB this cycle
    self._freed = set()   # stations / buffers freed this cycle
    try:
        self._writeback_stage()   # 1. one result on the CDB
        self._execute_stage()     # 2. count down latencies
        self._memory_stage()      # 3. loads / stores through the cache
        self._branch_stage()      # 4. resolve branches, flush on a mispredict
        issued = self._issue_stage()   # 5. issue one instruction
        self._fetch_stage(issued)      # 6. refill the instruction queue
    except Exception as exc:
        self._fail(f"Cycle {self.cycle}: {exc}")   # stop with a message
        return
    self.stats.tick()
```

The fixed order gives these timing rules:

* An instruction issued in cycle *c* starts executing in *c+1* at the earliest.
* A value broadcast on the CDB in cycle *t* is used to start executing in
  *t+1*: the broadcast itself takes the cycle.
* A station or buffer freed in cycle *t* takes a new instruction in *t+1*.

## 5. Tomasulo

### 5.1 Issue

One instruction per cycle, in program order, goes into a free station of its
type. If there is none, issue stalls (structural hazard) until one is freed.

| Pool | Instructions |
|---|---|
| ADD | ADD.D, SUB.D |
| MUL | MUL.D, DIV.D |
| INT | ADDI, SUBI, BNE, BEQ |
| Load / Store buffers | LW, LD, L.D / SW, SD, S.D |

Ready operands are copied into **Vj/Vk**. A missing operand stores the tag of
the station that will produce it in **Qj/Qk**. The destination register is then
renamed to the new station's tag.

In Figure 2, ADD.D waits on `MUL1`, the store waits for its value from `ADD1`,
and BNE waits for R1 from `INT1`.

![Figure 2: Tomasulo at cycle 16 of the example loop: renaming tags in Qj/Qk, a store
waiting for its value, and the BNE waiting for R1.](img/spec_running.png)

### 5.2 Execute

A station starts when both operands are ready and counts down its latency. Each
instruction type has its own latency, so DIV.D can be slower than MUL.D.

### 5.3 CDB: two results in the same cycle

There is **one** bus, so only one result can be broadcast per cycle. Every cycle
the engine collects all candidates: finished ALU stations **and** finished
loads. The **oldest** instruction (smallest issue number) wins. The others keep
their result, stay busy, and try again next cycle (`src/writeback/cdb.py`):

```python
def arbitrate(candidates):
    """Pick the CDB winner for this cycle: the oldest instruction."""
    ordered = sorted(candidates, key=lambda candidate: candidate.sequence)
    if not ordered:
        return None, []
    return ordered[0], ordered[1:]      # (winner, losers)
```

**Why oldest first:**

* **No starvation:** a waiting result becomes the oldest sooner or later.
* **Program order:** easy to follow and to check by hand.
* **Deterministic:** the same program always gives the same timing table.

**Example (`raw_hazard.asm`, cycle 7).** SUB.D (issued in cycle 2) and the last
ADD.D (issued in cycle 4) both finished in cycle 6. SUB.D is older, so it
broadcasts F4 in cycle 7. ADD.D waits and broadcasts in cycle 8. The CDB banner shows both (Figure 3).

![Figure 3: Cycle 7 of `raw_hazard.asm`. ADD2 (SUB.D) is on the CDB; ADD3 also finished and waits for the
bus.](img/cdb_conflict.png)

**What a broadcast does.**

1. Every station and buffer waiting on the tag takes the value. It starts
   executing next cycle.
2. The register file is written **only if the register still waits for that
   tag** (`src/writeback/writeback.py`). This handles WAW: if a newer
   instruction already renamed the register, the older result does not
   overwrite it.
3. R0 is never written, so it stays 0.

```python
def write_register(destination, tag, value, fp_registers, int_registers):
    destination = (destination or "").upper()
    if not destination or destination == "R0":
        return False                       # R0 always stays 0
    registers = fp_registers if destination.startswith("F") else int_registers
    # WAW-safe: only written if the register still waits for this tag
    return registers.write_if_current(destination, tag, value)
```

Stores and branches never use the CDB: nothing waits for a value from them.

### 5.4 Hazards

* **RAW:** the instruction waits for the producer's tag on the CDB.
* **WAR:** removed by renaming, because the old value was copied at issue.
  `war_hazard.asm` shows it: F4 = 6 + 5 = 11 uses the old F5, even though SUB.D
  writes F5 = −1 first.
* **WAW:** only the newest producer writes the register (§5.3).
  `waw_hazard.asm` ends with F1 = 9 from the ADD.D, not 6 from the slower MUL.D.

## 6. Memory and cache

### 6.1 Addressing strategy

* Memory is **byte addressed** and little endian: an array of bytes, each 8 bits.
* LW / SW move **4 bytes**; LD / SD and L.D / S.D move **8 bytes**.
* Effective address = base register + offset, e.g. `L.D F0, 8(R1)` with R1 = 16
  reads bytes 24 to 31.
* The cache is **fully associative**. An address is split into:
  * block number = address ÷ block size (this is the **tag**)
  * offset = address mod block size

  The tag is compared with every cache line.
* An access that crosses a block boundary needs **both** blocks.

**Worked example** (block size 8 bytes):

| Access | Bytes | Block (tag) | Offset |
|---|---|---|---|
| `LW` at 20 | 20–23 | 2 | 4 |
| `L.D` at 16 | 16–23 | 2 | 0 |
| `L.D` at 20 | 20–27 | 2 **and** 3 | 4 |

```python
def _get_block_tags(self, address, num_bytes):
    """All block numbers touched by [address .. address + num_bytes - 1]."""
    first_block = address // self.block_size
    last_block = (address + num_bytes - 1) // self.block_size
    return list(range(first_block, last_block + 1))
```

### 6.2 Initial state

* Before a run, every 8-byte slot of memory holds a **random value from 1 to
  10**. It is written as a double (for L.D) or as an integer (for LD/LW),
  whichever the user picks.
* The cache starts **empty**, so the first access to any block is a
  (compulsory) miss.

### 6.3 Hits, misses and the write policy

* **Hit:** takes the hit latency.
* **Miss:** takes **hit latency + miss penalty**, and copies the whole block
  from memory into the cache. Only data accesses go through the cache;
  instruction fetch never misses.
* **Replacement:** when the cache is full, the least recently used (LRU) line is
  replaced.
* **Write policy: write-through + write-allocate.**
  * *Write-through:* every store updates the cache **and** memory at once. So
    memory always matches the cache: no dirty bits, and no extra delay when a
    line is replaced.
  * *Write-allocate:* a store that misses first brings the block into the cache.
    So a later load of the same block (the usual "write, then read it back"
    pattern) hits instead of paying the miss penalty again.
  * Both are simple to explain and to check: after every store, the cache and
    memory panels show the same value.

![Figure 4: Memory and cache after the example loop: the four stored values (yellow) are
in memory and in the cache. 4 hits, 4 misses.](img/spec_memory_cache.png)

### 6.4 Load and store buffers

* A load/store computes its effective address in program order before it enters
  its buffer (§7).
* Up to **two memory operations run at once**, oldest first. We assume they
  access different cache blocks.
* A load broadcasts its value on the CDB (and competes for the bus like any other
  result, §5.3). A store writes the cache and frees its buffer.

## 7. Address clashes

A load and a store **clash** when their byte ranges overlap, e.g. an 8-byte S.D
at 16 and an LW at 20.

**Our approach:** the effective address is computed **before** the instruction
enters a buffer, in program order. The new instruction is then compared with the
address field (A) of the active buffer entries:

| New instruction | Not issued while an active … overlaps its address | Hazard |
|---|---|---|
| Load | store in the store buffer | RAW |
| Store | store in the store buffer | WAW |
| Store | load that has not read its value yet | WAR |

Loads never block loads.

On a clash, the instruction is **not issued**. Issue is in order, so everything
behind it waits too, and it retries every cycle. The queue shows the reason, e.g.
`not issued: address clash with Store1 (address 16)`.

```python
mine = (address, address + BYTE_SIZES[data_type])
others = [*store_buffers]                    # RAW (load) / WAW (store)
if not is_load:                              # WAR: loads not read yet
    others += [ld for ld in load_buffers if ld.state != BufferState.DONE]
for other in others:
    theirs = _entry_range(other)
    if theirs is None or (mine[0] < theirs[1] and theirs[0] < mine[1]):
        return other                         # byte ranges overlap -> clash
```

The same rules are checked again just before the cache access, as a safety net.

![Figure 5: `memory_clash.asm`, cycle 6: S.D F2, 0(R1) is writing address 16, so
L.D F4, 0(R1) of the same address is not issued (address clash with Store1), and
the instructions behind it wait.](img/address_clash.png)

## 8. Branches

### 8.1 Predictor

* One 2-bit saturating counter, with no pattern history table (the test code
  has one branch). The bits **start at 11**.
* Taken moves the counter up and not taken moves it down. It stays between 00
  and 11, and 10 and 11 predict taken.
* In a loop, only the exit is mispredicted (11 → 10).

Branches (BNE, BEQ) compare integer registers and run in the **integer
reservation stations**. A branch waits for its two
registers like any instruction, counts down the branch latency, compares the
values, and never uses the CDB.

### 8.2 Our approach: follow the prediction, but do not execute past it

1. **At issue:** fetch continues at the predicted address, and a **checkpoint**
   of both register files (values and rename tags) is saved.
2. **While the branch is unresolved:** later instructions may issue (they take
   stations and rename registers), but they may **not execute or access
   memory**.
3. **Correct prediction:** the checkpoint is dropped and the waiting instructions
   run.
4. **Mispredict:** every station and buffer issued after the branch is
   **flushed**, the registers are restored from the checkpoint, and fetch
   restarts at the correct address in the same cycle.

**Why:** there is no reorder buffer. A wrong-path instruction that had already
written a register or memory could not be undone. Because nothing after the
branch executes, a flush only has to undo issue.

**Keeping the checkpoint correct.** Every CDB broadcast is also applied to the
checkpoints. Example: ADD.D F1 issues before the branch, and a wrong-path SUB.D
renames F1. The ADD.D finishes, and the register file ignores its value because
F1 now waits for the SUB.D. The checkpoint takes the value, so after the flush F1
holds the ADD.D's result instead of waiting forever.

## 9. Regular pipeline

**Stages:**

* `IF`, `ID`.
* `EX` for integer operations, address calculation and branches.
* Pipelined FP units, so a new operation can enter every cycle (DIV.D
  included): `A1..An` (add/sub), `M1..Mn` (multiply), `DIV1..n` (divide).
* `MEM`: loads and stores use the cache (hit, or hit + penalty); other
  instructions pass through.
* `WB`.

**Forwarding.** A result can be used the cycle after the last EX stage, or after
the last MEM cycle for a load. An instruction waits in ID (shown as `s`) until
its operands will be ready. A store needs its data only when it enters MEM.

```python
def _available(self, item, register, t) -> bool:
    """Can `register` be read, or forwarded, at the start of cycle t?"""
    if register is None or register.upper() == "R0":
        return True
    producer = self._producer(item, register)   # youngest older writer
    return producer is None or (
        producer.ready_cycle is not None and producer.ready_cycle < t)
```

**Branches** are predicted at fetch with the same 2-bit counter and resolved at
the end of ID. On a mispredict, the one wrongly fetched instruction is flushed.

**Other hazards:**

* WAW: an instruction waits in ID while an older one with the same destination
  would write after it.
* WAR cannot happen, because operands are read in order.
* Structural hazards (stage slots, one cache port, one register write port) are
  detected every cycle. When several results want WB together, the oldest writes
  first.

![Figure 6: Regular pipeline timing table for raw_hazard.asm: SUB.D and MUL.D stall one
cycle in ID until F1 can be forwarded; the FP adder and multiplier are
pipelined.](img/pipeline_raw.png)

The pipeline view also shows the register files, the cache, memory, the
predictor and the statistics.

## 10. Testing

### 10.1 Automated tests

`python -m pytest` runs **157 tests, all passing**:

| Tests | What they prove |
|---|---|
| parser (30), fetch queue (14) | syntax, labels, error line numbers; PCs, redirect, flush |
| issue/execute (20), engine (25) | renaming, latencies, stalls; timing rules, oldest-first CDB, WAW-safe writes, loads/stores, error messages |
| branches (14 + 9) | 2-bit diagram from 11, checkpoints, flush, loops end to end |
| address clashes (18) | RAW / WAR / WAW, partial overlap, the branch gate |
| pipeline (10) | forwarding, stalls, pipelined FP units and DIV.D, miss = hit + penalty, a waiting store keeps its old value |
| GUI (12), programs (5) | configuration panel and toolbar; every number in the table below |

### 10.2 Test programs

Each program in `programs/` has its expected results in `programs/README.md`.
With the GUI's start-up settings (FP add/sub 2, multiply 4, divide 4, integer 1,
branch 1; 3 add, 2 mul, 2 integer stations, 3 load and 3 store buffers; cache 32
bytes, block 8, hit 1, penalty 10):

| Program | What it tests | Tomasulo | Pipeline | Final values |
|---|---|---|---|---|
| `raw_hazard` | RAW waits, CDB conflict | 9 cycles | 11 | F1 = 5, F4 = 0, F6 = 35, F8 = 14 |
| `war_hazard` | WAR removed by renaming | 9 | 11 | F4 = 11 (old F5) |
| `waw_hazard` | WAW: late MUL.D does not overwrite F1 | 8 | 10 | F1 = 9, F6 = 16 |
| `fp_units` | all four FP operations in parallel | 9 | 11 | F1 = 8, F4 = 4, F5 = 12, F6 = 3 |
| `memory_clash` | address clashes RAW / WAR | 27 | 30 | R1 = 16, F4 = 5, F10 = 9 |
| `clash_lecture` | four accesses to the same address through different base registers | 36 | 45 | F2 = 11, address 24 = 33 |
| `branch_mispredict` | mispredict and flush, bits 11 → 10 | 8 | 11 | R3 = 1, R4 = 2 |
| `int_loop` | loop with LW/SW: only the exit is mispredicted | 29 | 31 | R2 = 30, R5 = 30 |
| `spec_loop` | the example code from the project description | 69 | 90 | R1 = 32, 1 mispredict |

Starting from the same memory contents, both architectures give the same final
registers and memory for every program. Tomasulo needs fewer cycles on every
program because independent instructions keep issuing and executing while
others wait for an operand or a cache miss.

![Figure 7: Timing tab after the example loop: issue, execute and write-back cycles of the
last iteration, plus statistics (69 cycles, IPC 0.377, 1 mispredict, 1 flushed
instruction) and the predictor (11 → 10).](img/spec_timing.png)

### 10.3 Extra checks

* **Random programs vs. a reference.** Thousands of random programs (loops,
  every hazard type, overlapping loads/stores, random sizes and latencies) gave
  the same final registers and memory as a simple one-instruction-at-a-time
  interpreter, with at most one CDB broadcast per cycle and every instruction
  taking exactly its latency.
* **Bad input.** Addresses outside memory, DIV.D by zero and endless loops stop
  the run with a message instead of crashing.
* **GUI.** Every program was loaded, stepped, reset and run to the end in both
  architectures.

## 11. Assumptions

* One instruction is issued per cycle, in program order.
* The two parallel memory operations access different cache blocks.
* Only double precision (`.D`) is supported; `.S` is rejected.
* R0 is always 0.
* Branch targets are labels; instructions are 4 bytes, so PCs are 0, 4, 8, ….
* Instruction fetch never misses (only data accesses use the cache).

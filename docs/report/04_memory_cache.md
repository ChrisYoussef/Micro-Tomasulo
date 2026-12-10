## Memory, data cache and load/store buffers

Files: `src/memory/memory.py`, `src/memory/data_cache.py` and
`src/memory/load_store_buffers.py`.
Tests: `tests/test_engine.py`, `tests/test_memory_ordering.py` and
`tests/test_pipeline.py`.

### Memory: addressing and initial values

* Memory is a **byte-addressed** array of bytes (spec note: "an array of bytes
  where each element is 8 bits"). Its size is set by the user (default 4096).
* Values are stored **little endian**. `LW/SW` move 4 bytes (32-bit integer),
  `LD/SD` 8 bytes (64-bit integer), and `L.D/S.D` 8 bytes (IEEE double).
* Effective address = base register + offset, for example `0(R1)`. An address
  outside memory stops the run with a message.
* **Initial state (course note 3.1):** before a run, every aligned 8-byte slot
  (addresses 0, 8, 16, …) holds a random **value from 1 to 10**. Filling single
  bytes with 1..10 would make an 8-byte `L.D` read a meaningless number such as
  1.5e-284, so the value is written in the format the program loads. The GUI
  setting "Initial memory values" picks **doubles** (1.0–10.0, for `L.D`) or
  **integers** (1–10, for `LD`; little endian, so `LW` at the slot address reads
  the same value). The Memory panel shows each row as bytes and also as a double
  and as an integer.

### Data cache: placement and lookup

* **Fully associative** (allowed by the spec). The cache has
  `cache size / block size` lines, and any block can go in any line.
* An address splits into `block number = address // block size` (the tag) and
  `offset = address % block size`. A lookup compares the tag with every valid
  line.
* An access that crosses a block boundary (for example an 8-byte `L.D` at
  address 12 with 16-byte blocks) needs both blocks. It is a hit only if both
  are present.
* **Replacement: LRU.** When every line is valid, the least recently used line
  is replaced.
* **Initial state (course note 3.2):** every line is invalid, so the first access
  to each block is a **compulsory miss**.
* Only data accesses use the cache. Instructions are never cached, as the spec
  says.

### Timing: hit and miss (course note 3.7)

When a buffer entry starts its access, `begin_access` checks the cache:

* **Hit:** the access takes `hit latency` cycles.
* **Miss:** it takes `hit latency + miss penalty` cycles, and the block is
  loaded into the cache.

The hit or miss is **counted at that moment**, so the counters always match the
latency that was charged. Suppose an access starts while an earlier miss is
still loading the same block (only possible when two memory operations touch the
same block at once, which the course notes say to assume does not happen). That
access is charged as a miss and counted as one.

### Write policy (course note 3.5): write-through + write-allocate

* **Write hit:** the cache line *and* memory are updated (write-through).
* **Write miss:** the block is first loaded into the cache (write-allocate), then
  written as on a hit.

Why: write-through keeps memory always equal to the cache, so the Memory panel
is always correct, and a replaced line never needs to be written back. This
means no dirty bits and no extra write-back delay to explain or show.
Write-allocate makes a store followed by a load of the same data (the pattern of
the spec loop) hit in the cache. Every store is charged the same latency as a
load: hit latency, plus the miss penalty on a miss.

### Load and store buffers (Tomasulo)

* `Load1..n` and `Store1..n` are sized by the user. When a load or store issues,
  it takes a free buffer, or stalls if none is free. It records its base
  register value (or the tag of its producer), and a store also records its
  data value or tag. A load renames its destination register like any other
  instruction.
* A buffer moves through the states WAITING_ADDR (the base register is not ready
  yet), WAITING_MEM (the address is computed), EXECUTING (accessing the cache),
  and DONE.
* **Two memory operations at once (course note 2.2):** up to `memory_ports = 2`
  entries can be in EXECUTING at the same time. The oldest waiting entries start
  first.
* Address clashes are checked at issue: a load/store whose address matches an
  active entry is not issued to its buffer (branch and memory-ordering
  section). The same check runs again before the cache access as a safety net.
* A finished load broadcasts its value on the CDB. A finished store has already
  written the cache and is freed.

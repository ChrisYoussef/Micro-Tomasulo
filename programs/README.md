# Test programs and what to expect

All numbers below use the settings the GUI **starts with** (do not change them):
FP add/sub 2, FP multiply 4, FP divide 4, integer 1, branch 1; stations add 3,
mul 2, integer 2, load 3, store 3; cache 32 bytes, block 8, hit 1, miss
penalty 10; memory 128 bytes, 2 memory operations in parallel.

How to run one:

1. **Load program…** and pick the file.
2. In **Initial registers**, enter the values listed for the program (if any).
3. Pick the architecture (Tomasulo or Regular pipeline) and press **Apply
   configuration**.
4. **Step** cycle by cycle, or **Run to end**.

`tests/test_example_programs.py` checks every number in this file automatically.

| Program | Registers to set | Tomasulo | Pipeline | Mispredicts |
|---|---|---|---|---|
| `raw_hazard.asm` | F2=2 F3=3 F5=5 F7=7 F9=9 | 9 cycles | 11 cycles | 0 |
| `war_hazard.asm` | F2=2 F3=3 F5=5 F6=6 F7=7 | 9 | 11 | 0 |
| `waw_hazard.asm` | F2=2 F3=3 F4=4 F5=5 F7=7 | 8 | 10 | 0 |
| `fp_units.asm` | F2=6 F3=2 | 9 | 11 | 0 |
| `memory_clash.asm` | F2=5 F8=9 | 27 | 30 | 0 |
| `clash_lecture.asm` | F1=11 F3=33 | 36 | 45 | 0 |
| `branch_mispredict.asm` | none | 8 | 11 | 1 |
| `int_loop.asm` | none | 29 | 31 | 1 |
| `spec_loop.asm` | F4=2 F6=1 | 69 | 90 | 1 |

---

### `raw_hazard.asm`: read after write
Expected: **F1 = 5, F4 = 0, F6 = 35, F8 = 14**.
Watch (Tomasulo): SUB.D and MUL.D wait in their stations with `wait ADD1` until
ADD.D broadcasts F1 in cycle 4. The fourth instruction issues after that, so it
reads F1 directly. In cycle 7 two results finish together: the banner shows the
older SUB.D on the CDB and the ADD.D waiting a cycle.

### `war_hazard.asm`: write after read
Expected: **F1 = 6, F4 = 11, F5 = −1**.
F4 = 6 + 5 = 11 proves ADD.D used the **old** F5 (5), even though SUB.D writes
F5 = −1 before ADD.D executes. Renaming removed the WAR hazard.

### `waw_hazard.asm`: write after write
Expected: **F1 = 9 (not 6), F6 = 16**.
The slow MUL.D writes F1 last in time, but F1 already belongs to the ADD.D. The
register file ignores the MUL.D's broadcast (WAW handled by renaming).

### `fp_units.asm`: all four FP operations
Expected: **F1 = 8, F4 = 4, F5 = 12, F6 = 3**.
Watch: ADD.D and SUB.D run in the add stations and MUL.D and DIV.D in the mul
stations, several at the same time (cycles 4–7). In the pipeline the adder
(`A1 A2`), multiplier (`M1..M4`) and divider (`DIV1..DIV4`) are pipelined: a new
instruction enters each cycle.

### `memory_clash.asm`: address clashes (Lecture 13, Part 2)
Expected: **R1 = 16, F4 = 5, F10 = 9, F6 = a random value 1–10** (memory is
random). As in Lecture 13 (slides 32–34), a load/store computes its address
first and is **not issued** to its buffer while that address matches an active
entry. Watch the Status column of the instruction queue (Tomasulo):

| Instruction | Issue | Executes | Why |
|---|---|---|---|
| S.D F2, 0(R1) | 3 | 4–14 | waits at issue in cycle 2 for R1; first access to block 2: **miss** (1 + 10) |
| L.D F4, 0(R1) | 14 | 15 | `not issued: address clash with Store1` in cycles 4–13 (RAW) |
| L.D F6, 8(R1) | 15 | 16–26 | no clash, but issue is in order, so it waits behind the L.D above; miss |
| S.D F8, 0(R1) | 16 | 17 | the L.D F4 of address 16 has already read: no WAR, issues |
| L.D F10, 0(R1) | 17 | 18 | Store1 was freed in 17 (written in 17): reads 9 |

Cache: 3 hits, 2 misses.

### `clash_lecture.asm`: the Lecture 13 slide 26 pattern
Expected: **F2 = 11, R5 = 7**, F0 and F4 = random values 1–10, and memory
address 24 ends as 33. Four accesses with different base registers (R1=10, R2=8,
R3=6, R4=4) all reach address 24, so they must run strictly in program order.
Watch the Status column of the instruction queue (Tomasulo):

| Instruction | Issue | Executes | Why |
|---|---|---|---|
| L.D F0, 14(R1) | 6 | 7–17 | first access to block 24: **miss** (1 + 10) |
| S.D F1, 16(R2) | 17 | 18 | `not issued: address clash with Load1 (address 24)` in cycles 7–16 (WAR) |
| L.D F2, 18(R3) | 18 | 19 | RAW: issued once S.D F1 has written; reads 11 |
| S.D F3, 20(R4) | 19 | 20 | WAR/WAW: issued once L.D F2 has read; mem[24] = 33 |
| L.D F4, 40(R0) | 20 | 21–31 | different address: no clash; miss on block 40 |
| SW R6, 48(R0) | 22 | 24–34 | miss on block 48 |
| LW R5, 48(R0) | 34 | 35 | `address clash with Store1 (address 48)` in cycles 23–33 (RAW); R5 = 7 |

Cache: 4 hits, 3 misses. If F2 were not 11, the load would have overtaken the
store (RAW broken); if memory 24 were not 33 at the end, the two stores ran out
of order (WAW broken).

### `branch_mispredict.asm`: mispredict and flush
Expected: **R3 = 1, R4 = 2**, 1 mispredict, prediction bits **11 → 10**.
The bits start at 11 (predict taken), but R1 = R2 so the BNE is **not taken**.
* Tomasulo: the BNE issues in cycle 4 (it waits for a free integer station),
  resolves in cycle 5, the wrongly fetched instruction is dropped, and ADDI R3
  issues in cycle 5.
* Pipeline: the BNE waits in IF for R2 (cycle 4), resolves in ID (cycle 5). The
  instruction fetched at the target in cycle 5 is shown **flushed**, and ADDI R3
  is fetched in cycle 6.

### `int_loop.asm`: loop with one branch
Expected: **R1 = 0, R2 = 30, R5 = 30**, 1 mispredict (the exit), bits end at
**10**. The loop runs 3 times. The first two BNEs are predicted taken correctly,
and only the exit is wrong. The SW misses the cache (11 cycles). The LW of the
same address is **not issued** until the SW has written (cycles 17–26 show
`not issued: address clash with Store1`), then hits.

### `spec_loop.asm`: the example from the project description
Expected: **R1 = 32, R2 = 32**, 1 mispredict (exit), bits **10**, 4 cache misses
(one per 8-byte block, since every iteration touches a new block). F0 and F2
depend on the random memory: F2 = F0 × 2 + 1 for the last element. Every memory
slot 0, 8, 16, 24 ends up holding F0 × 2 + 1 for its own original value.
Tomasulo needs 69 cycles and the pipeline 90. In every iteration the S.D writes
the same address its L.D reads, so the S.D is **not issued** until that L.D has
read memory (WAR, Lecture 13 slide 33); the miss is 11 cycles, so issue stalls
there each iteration. The pipeline is still slower: it stalls the MUL.D for every
L.D miss and cannot overlap anything with it.

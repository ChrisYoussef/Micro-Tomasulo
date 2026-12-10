# ruff: noqa: T201  (command-line script: printing is its output)
"""Run the bundled test programs and check them against hand-calculated timing.

Usage::

    python run_tests.py                 # all programs, one line each
    python run_tests.py --verbose       # also print each timing table
    python run_tests.py raw_hazard      # only the named program(s)

Exit status is 0 when every check passes and 1 otherwise.

How the expected numbers were calculated (Tomasulo mode, default Config):
latencies add/sub = 2, mul/div = 4, int = 1, branch = 1; cache hit = 1,
miss penalty = 10 (a miss takes 1 + 10 = 11 cycles); block 16 bytes.
Each cycle runs writeback -> execute -> memory -> branch -> issue -> fetch, so:

* one instruction issues per cycle, in order, if a station/buffer is free;
* an instruction issued in cycle c with ready operands starts executing in c+1;
* an operation of latency L that starts in s finishes in s+L-1 and writes back in
  s+L, if it wins the CDB (one broadcast per cycle, oldest instruction first);
* a station waiting on a tag captures it in the broadcast cycle and starts in
  that same cycle (writeback runs before execute);
* an instruction issued in the broadcast cycle reads the new value directly;
* a branch resolves in the branch stage; on a mispredict, issue resumes at the
  correct PC in the same cycle.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.engine import Config, TomasuloEngine  # noqa: E402
from src.parser import parse_program_file  # noqa: E402

PROGRAMS = ROOT / "programs"


@dataclass(frozen=True)
class Expected:
    """(issue, exec_start, exec_end, writeback) for one static instruction."""

    issue: int
    exec_start: int
    exec_end: int
    writeback: int


@dataclass(frozen=True)
class Case:
    name: str
    description: str
    config: dict = field(default_factory=dict)
    cycles: int | None = None
    # One row per static instruction, in program order. Leave empty for loops:
    # the engine keeps one timing record per PC, so a loop's rows are ambiguous.
    timing: tuple[Expected, ...] = ()
    registers: dict[str, float | int] = field(default_factory=dict)
    mispredicts: int | None = None
    known_issue: str = ""  # set while the engine has an open bug for this case


E = Expected

# Timing rule (CSEN 702 lectures 11-13 + Practice Assignment 7, whose solution is
# checked in tests/test_engine.py): a value broadcast on the CDB in cycle t is used
# to START executing in cycle t+1, not in t, and a station freed in cycle t takes a
# new instruction in cycle t+1.
CASES = (
    Case(
        "raw_hazard",
        "RAW on F1: SUB/MUL wait for ADD1's tag; the 4th ADD issues as F1 is written",
        config={"fp_initial_values": {"F2": 2.0, "F3": 3.0, "F5": 5.0, "F7": 7.0, "F9": 9.0}},
        cycles=9,
        timing=(
            E(1, 2, 3, 4),  # ADD.D F1, F2, F3
            E(2, 5, 6, 7),  # SUB.D F4, F1, F5   grabs F1 in 4, starts in 5
            E(3, 5, 8, 9),  # MUL.D F6, F1, F7   grabs F1 in 4, starts in 5
            E(4, 5, 6, 8),  # ADD.D F8, F1, F9   issued in 4, F1 already in the RF;
                            #                    done in 6, loses the CDB to SUB in 7
        ),
        registers={"F1": 5.0, "F4": 0.0, "F6": 35.0, "F8": 14.0},
    ),
    Case(
        "war_hazard",
        "WAR on F5 removed by renaming; MUL/SUB CDB conflict in cycle 6 (older wins)",
        config={"fp_initial_values": {"F2": 2.0, "F3": 3.0, "F5": 5.0, "F6": 6.0, "F7": 7.0}},
        cycles=9,
        timing=(
            E(1, 2, 5, 6),  # MUL.D F1, F2, F3
            E(2, 7, 8, 9),  # ADD.D F4, F1, F5   grabs F1 in 6, starts in 7; holds old F5
            E(3, 4, 5, 7),  # SUB.D F5, F6, F7   done in 5, loses the CDB to MUL in 6
        ),
        registers={"F1": 6.0, "F4": 11.0, "F5": -1.0},
    ),
    Case(
        "waw_hazard",
        "WAW on F1: the late MUL broadcast must not overwrite the ADD's F1",
        config={"fp_initial_values": {"F2": 2.0, "F3": 3.0, "F4": 4.0, "F5": 5.0, "F7": 7.0}},
        cycles=8,
        timing=(
            E(1, 2, 5, 6),  # MUL.D F1, F2, F3   broadcasts in 6, F1 not updated
            E(2, 3, 4, 5),  # ADD.D F1, F4, F5
            E(3, 6, 7, 8),  # ADD.D F6, F1, F7   gets 9 from the CDB in 5, starts in 6
        ),
        registers={"F1": 9.0, "F6": 16.0},
    ),
    Case(
        "spec_loop",
        "Spec example: 4 iterations, cache misses on blocks 0 and 16, exit mispredict",
        # 52 with the course rules: a value from the CDB is used in t+1, and the
        # S.D is not issued while the L.D of the same address (same iteration) has
        # not read memory yet (address clash at issue, Lecture 13 slides 32-34).
        # It was 48 when clashes were only checked before the memory access.
        cycles=52,
        registers={"R1": 32, "R2": 32},
        mispredicts=1,
    ),
)


@dataclass
class Result:
    case: Case
    failures: list[str]
    snapshot: object
    source_lines: list[str]

    @property
    def passed(self) -> bool:
        return not self.failures


def run_case(case: Case) -> Result:
    program = parse_program_file(PROGRAMS / f"{case.name}.asm")
    engine = TomasuloEngine(Config(**case.config))
    engine.load_program(program.instructions)
    snapshot = engine.run()
    failures: list[str] = []

    if snapshot.note:
        failures.append(f"engine stopped: {snapshot.note}")
    if case.cycles is not None and snapshot.cycle != case.cycles:
        failures.append(f"total cycles {snapshot.cycle}, expected {case.cycles}")

    if case.timing:
        records = {record["pc"]: record for record in snapshot.stats["instructions"]}
        for index, expected in enumerate(case.timing):
            record = records.get(index * 4, {})
            actual = tuple(record.get(key) for key in ("issue", "exec_start", "exec_end", "writeback"))
            if actual != tuple(vars(expected).values()):
                failures.append(
                    f"#{index + 1} {program.lines[index].instruction.opcode}: "
                    f"got {_fmt(actual)}, expected {_fmt(tuple(vars(expected).values()))}"
                )

    for name, value in case.registers.items():
        bank = snapshot.registers["F" if name.startswith("F") else "R"]
        if bank.get(name) != value:
            failures.append(f"{name} = {bank.get(name)!r}, expected {value!r}")

    if case.mispredicts is not None and snapshot.stats["mispredicts"] != case.mispredicts:
        failures.append(
            f"mispredicts {snapshot.stats['mispredicts']}, expected {case.mispredicts}"
        )
    return Result(case, failures, snapshot, [line.text for line in program.lines])


def _fmt(row: tuple) -> str:
    issue, start, end, writeback = (("-" if item is None else item) for item in row)
    return f"I{issue} E{start}-{end} W{writeback}"


def print_table(result: Result) -> None:
    records = {record["pc"]: record for record in result.snapshot.stats["instructions"]}
    print(f"    {'#':>2}  {'instruction':<22} {'issue':>5} {'exec':>7} {'wb':>4}   expected")
    for index, text in enumerate(result.source_lines):
        record = records.get(index * 4, {})
        start, end = record.get("exec_start"), record.get("exec_end")
        execute = f"{start}-{end}" if start is not None else "-"
        expected = ""
        if index < len(result.case.timing):
            row = result.case.timing[index]
            expected = f"{row.issue:>3} {row.exec_start:>3}-{row.exec_end:<3} {row.writeback:>3}"
        code = text.split(";")[0].strip()
        print(
            f"    {index + 1:>2}  {code:<22} {_dash(record.get('issue')):>5} {execute:>7} "
            f"{_dash(record.get('writeback')):>4}   {expected}"
        )
    snapshot = result.snapshot
    print(
        f"    cycles {snapshot.cycle}, mispredicts {snapshot.stats['mispredicts']}, "
        f"cache hits/misses {snapshot.cache['hits']}/{snapshot.cache['misses']}"
    )


def _dash(value: object) -> object:
    return "-" if value is None else value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("programs", nargs="*", help="program names (default: all)")
    parser.add_argument("-v", "--verbose", action="store_true", help="print timing tables")
    args = parser.parse_args(argv)

    known = {case.name: case for case in CASES}
    unknown = [name for name in args.programs if name not in known]
    if unknown:
        parser.error(f"unknown program(s): {', '.join(unknown)}; choose from {', '.join(known)}")
    selected = [known[name] for name in args.programs] if args.programs else list(CASES)

    failed = 0
    for case in selected:
        result = run_case(case)
        status = "PASS" if result.passed else "FAIL"
        print(f"{status}  {case.name:<12} {case.description}")
        for failure in result.failures:
            print(f"      - {failure}")
        if not result.passed and case.known_issue:
            print(f"      known issue: {case.known_issue}")
        if args.verbose:
            print_table(result)
            print()
        failed += not result.passed

    print(f"\n{len(selected) - failed}/{len(selected)} programs match the hand calculations")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

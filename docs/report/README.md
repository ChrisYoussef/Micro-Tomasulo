# Final report: how it is put together

Each person writes their part as one Markdown file in this folder. Person 1 merges
them, in this order, into the submitted report (spec: "explain your approach, code
structure, and test cases").

| # | File | Owner | Covers |
|---|------|-------|--------|
| 0 | `00_overview.md` | Person 1 | Goal, how to run, architecture diagram, cycle stage order |
| 1 | `01_parser_frontend_tests_controls.md` | Person 1 | Assembly format, fetch queue, test programs and hand calculations, config panel and toolbar |
| 2 | `02_issue_execute.md` | Person 2 | Issue, reservation stations, renaming, register files, ALU latencies |
| 3 | `03_cdb_writeback.md` | Person 3 | CDB arbitration ("two results in the same cycle" — required by the spec), writeback |
| 4 | `04_memory_cache.md` | Person 4 | Memory layout, addressing strategy, cache hit/miss, write policy and its justification |
| 5 | `05_branches_ordering.md` | Person 5 | 2-bit predictor, mispredict flush approach (required by the spec), address clashes |
| 6 | `06_engine_gui_views.md` | Person 6 | `step()` loop, Snapshot, Config, stats, GUI panels |
| 7 | `07_regular_pipeline.md` | | Regular in-order pipeline, forwarding, hazards, Tutorial 2 checks |
| 8 | `08_testing.md` | Person 1 | Unit-test summary per module, `run_tests.py` results, manual GUI checks |

Rules so the merge is painless:

* Start the file with a level-2 heading (`## Issue stage`), use `###` below it.
* Put screenshots in `docs/report/img/` and link them relatively.
* Each section answers: what the module does, the key design decision and why,
  which files, and which tests prove it.
* Anything the spec says we must "explain" goes in the owner's section: CDB
  conflicts (3), addressing strategy (4), cache write policy (4), branch flush
  approach (5).

`Report.md` (and `Report.pdf`) is the short report we submit. The numbered
files are the detailed notes behind it.

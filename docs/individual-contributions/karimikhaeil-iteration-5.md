# karimikhaeil — Iteration 5 issue #146

AI contribution: 50% or more AI-generated.

On November 29, 2026, Karim requested the next-due Release 2 benchmark harness.
Codex fetched main, verified #121 was merged and implemented the work on
`feature/146-execution-benchmarks`.

- [Design, alternatives and reproduction](../performance/issue-146-harness.md).
- [CI smoke and correctness tests](../../tests/test_execution_path_benchmark.py).
- [Maintained Wiki Performance page](../wiki/Performance.md).
- [Recorded results and raw evidence](../performance/issue-146-results.md).

The harness compares the same production Select/Rename/Filter chain through
Table fallback and frame-native execution, using identical isolated fixture and
Parquet sink blocks. Full manual trials cover 50k/150k/2M input rows with three
repeats; raw results and their limitations accompany the implementation. The
production source/retention limits, dependency lock and frontend stay unchanged.

Planned reviewer: `joedaswagger`; a technical pre-merge review remains required.
Stakeholder demonstration to Taconics and stakeholder approval remain pending.

AI-assisted files: `experiments/workloads/execution_paths.py`,
`experiments/workloads/compare_paths.py`, `tests/test_execution_path_benchmark.py`,
the experiment README, performance design/results/Wiki and this contribution
record, including the separate post-review smoke JSON. Codex generated the code
and ran the recorded checks at Karim's
direction. No separate personal implementation/verification by Karim, reviewer
approval or stakeholder signoff is claimed.

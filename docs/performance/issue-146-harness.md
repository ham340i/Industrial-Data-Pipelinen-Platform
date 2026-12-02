# Release 2 execution comparison harness — issue #146

AI contribution: 50% or more AI-generated.

[Recorded three-repeat measurements](issue-146-results.md) and
[raw JSON](issue-146-results.json) cover all requested sizes and both paths.

## Design and scope

This extends the [#35 workload experiment](../../experiments/workloads/README.md)
with a focused comparison of the merged #121 frame-native path. Both variants
use the current production executor and graph validation/lifecycle contracts.
Select, Rename and Filter run with `frame_native=False` in benchmark-only
subclasses for the Table fallback, and unmodified production classes for the
frame-native path. No class is monkey-patched and no production default changes.

The baseline is the **Table fallback on the current engine**, not a checkout of
Release 1. It isolates Table conversions from native execution; it does not
claim to compare all historical scheduler/retention changes. Lazy execution is
outside #146 and belongs to the later #148 report once its prerequisites merge.

## Chosen workload and alternatives

The deterministic chain is source → Select → Rename → Filter → Parquet sink.
The source generates four typed columns: increasing integer ID, nullable signed
integer reading, nullable Unicode label and an unused integer column. Select
drops the unused column, Rename changes `value` to `reading`, and Filter retains
non-null nonnegative readings. Cases use 50,000, 150,000 and 2,000,000 input rows;
the CI smoke case uses 1,000 rows. Empty input is separately tested.

An identical benchmark-only columnar source and sink are used on both paths.
This isolates the implemented transforms without making millions of Python
fixture dictionaries before the run. The sink writes real Parquet, but does not
register production artifacts or collect SQLite telemetry. Generation and sink
I/O are inside the execution timer. File-source ingestion, HTTP/UI latency,
governance and telemetry are not measured by this comparison.

Why not simply enlarge the #35 CSV/Join graph? Production source configuration
caps at one million rows and two million cells; default retained-data limits are
also below this workload. Reusing those settings would measure rejection rather
than #121's transformation paths. We keep those protections intact and use
explicit isolated benchmark-only limits: `max_rows=max(1,12*input_rows)` and
`max_cells=max(1,48*input_rows)`. These are experiment allowances, not recommended
production capacities or pre-allocation memory guarantees.

A fused lazy plan or changing production source limits would confound this
comparison. Both are deliberately excluded. Reusing a process for all repeats
would also contaminate high-water RSS, so every trial gets a fresh process and
container. An independent scalar oracle verifies every stored row rather than
trusting the same Polars expression twice or comparing only aggregate counts.

## Reproduce

From a clean checkout with Git, host Python 3.11+ and Docker running:

```sh
docker build -f docker/api.Dockerfile -t lps-execution-benchmark .
python -m experiments.workloads.compare_paths --smoke
python -m experiments.workloads.compare_paths --repeats 3
```

The host runner uses only the standard library. It prints progress to stderr
and the complete JSON report to stdout. To save UTF-8 JSON without shell encoding
changes (the command retains the report even if a trial fails):

```sh
python -c "import pathlib,subprocess,sys; r=subprocess.run([sys.executable,'-m','experiments.workloads.compare_paths'],stdout=subprocess.PIPE); pathlib.Path('local-path-results.json').write_bytes(r.stdout); sys.exit(r.returncode)"
```

The runner accepts bounded sizes and paths internally, repeat counts 1/3/5, and
no arbitrary SQL, expression, file destination or user-supplied Docker command.
Each container has two CPU equivalents, two Polars threads, a 4 GiB RAM limit,
4 GiB combined RAM-plus-swap limit (no extra swap allowance), a 256-process
limit, no network and a read-only repository mount. Actual settings and image
IDs are recorded from Docker inspection. Temporary outputs are removed by the
worker; the host removes only containers it created, including on failure.

Each worker has a 300-second timeout. Its lightweight supervisor records
OS-reported child peak RSS even after a worker failure/timeout when available.
If the container itself fails, missing measurements remain missing; no invented
execution time or memory is placed in successful summaries. The runner exits
nonzero after saving the report if any trial did not pass. Check `all_correct`,
statuses, exit codes and `oom_killed` rather than assuming a JSON file means
success. An unexplained signal termination is not automatically called an OOM.

## Measurement and correctness contract

- Three trials per size/path, with alternating path order; no parallel trials.
- Execution wall time covers `Executor.execute`: graph snapshot/validation,
  generation, source/transforms/sink, lifecycle and retained-data checks. Registry
  setup and graph construction precede the timer; independent file verification
  follows it. Throughput is input rows divided by this wall time.
- Execution peak RSS is the worker's high-water mark immediately after execution,
  including Python/native imports and setup, not incremental engine allocation.
  Worker and OS child peak RSS also include later independent verification and
  interpreter lifetime. The supervisor itself is excluded from child RSS, but
  shares the container's memory allowance.
- Arrow reads output in bounded batches. A separate Python scalar generator
  checks exact values, null/Unicode semantics, row count and row order. Output
  column order and integer/string types are checked. SHA-256 fingerprints and
  lifecycle events must agree across successful paths and repeats.
- Raw observations, source/lock hashes, revision, kernel, CPU model, package
  versions and Docker limits accompany min/median/max. Failed trials are counted
  and excluded from successful timing summaries. Three repeats cannot establish
  p95, an SLO, a stakeholder capacity limit or behavior under concurrency.
- OS caches and host scheduling are uncontrolled. This is not a cold-disk or
  stakeholder-machine benchmark. No guarantee of linear scaling is claimed.

## CI and attribution

`tests/test_execution_path_benchmark.py` is discovered by the existing backend CI.
It checks invalid sizes/path, fixture/oracle boundaries, empty/1,000-row path
parity, lifecycle equivalence, zero native Table conversions, fresh-worker JSON
measurements and failure exclusion. Resource-measurement cases run on Linux;
cross-platform correctness cases still run on Windows. Full-size timing runs
are manual and no brittle performance threshold is added to CI.

```sh
python -m pytest tests/test_execution_path_benchmark.py -q
python -m mypy --explicit-package-bases experiments/workloads/execution_paths.py experiments/workloads/compare_paths.py tests/test_execution_path_benchmark.py
```

Planned technical reviewer: `joedaswagger`; their technical review comment is
required before merge. Stakeholder demonstration/status is pending; neither a
test run nor publication implies Taconics approval. Codex implemented the
harness, tests and documentation at Karim's direction. Personal implementation
or separate manual verification by Karim is not asserted.

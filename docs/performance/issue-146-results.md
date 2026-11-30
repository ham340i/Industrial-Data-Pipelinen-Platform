# Release 2 execution-path benchmark results — issue #146

AI contribution: 50% or more AI-generated.

Measured November 29, 2026 on harness revision
`dfadeeb3c1cd57fb3ce0d00b1e0fd174dbfda79f`, based on main `52be8fe` after
merged frame-native prerequisite #121. Results/docs are a later evidence-only
change. This report establishes the #146 baseline; it is not the final Release 2
candidate/lazy comparison tracked by #148.

## Method and machine

- [Design, alternatives and reproduction](issue-146-harness.md).
- [All raw observations, source/lock hashes and actual Docker settings](issue-146-results.json).
- [Post-review Docker smoke evidence](issue-146-smoke-results.json).
- [CI smoke and correctness tests](../../tests/test_execution_path_benchmark.py).

Command: `python -m experiments.workloads.compare_paths` after building the
repository's digest-pinned/hash-locked API environment as `lps-execution-benchmark`.
Each of three sizes ran three times per path in separate containers, alternating
path order. All 18 trials succeeded; none timed out or was reported OOM-killed.
The complete saved report has `all_correct: true` and no failed attempts.

Machine: Intel Core i7-10750H at nominal 2.60 GHz, Linux x86_64 / WSL2 kernel
5.15.167.4. Runtime: Python 3.12.15, Polars 1.44.2, PyArrow 25.0.1,
Pydantic 2.13.5. Docker inspection confirms two CPU equivalents, 4 GiB RAM,
4 GiB combined RAM-plus-swap allowance, 256-process cap and no network; Polars
uses two threads. The visible 12 logical CPUs are host topology, not the quota.
Image IDs and full machine details are in each observation. Host load, CPU
frequency and filesystem caches were not controlled; three repeats do not
establish p95 or an SLO.

## Dataset, equivalent paths and correctness

The source deterministically generates 50,000 / 150,000 / 2,000,000 rows with
integer IDs, nullable signed readings, nullable Unicode labels and an unused
integer column. The graph selects three columns, renames the reading, filters
non-null nonnegative readings and writes a Parquet result. Source generation
and sink I/O are inside the timer. The same benchmark-only native source/sink
serve both paths; **only the three production transforms switch between Table
fallback and their frame-native implementation**. The graph fingerprint is
identical per size. No production source/retention configuration was changed.

Each Parquet file is independently checked in bounded Arrow batches against a
pure-Python scalar oracle. Exact values, null/Unicode semantics, count, order,
column names and integer/string types pass. Output counts are 22,950 / 68,850 /
918,090 respectively. Output fingerprints and SDK lifecycle-event sequences
match across paths and repeats. The smoke test also proves zero Table
conversions on the native chain, with controls that exercise actual Table
fallback, and covers empty input and invalid configuration.

## Observations

Times below cover `Executor.execute`, not total container lifetime or
verification. Registry setup and graph construction precede the timer. Peak
execution RSS is a process high-water mark read immediately after execution,
including imports/setup; it is not incremental engine allocation. Whole-worker
RSS also includes independent Arrow/Python verification and interpreter lifetime.

| Input rows | Path | Execution median [min–max], s | Execution peak RSS median, MiB | Whole-worker peak RSS median, MiB |
|---|---|---|---|---|
| 50,000 | Table fallback | 3.3377 [3.0525–3.7381] | 192.12 | 212.87 |
| 50,000 | Frame-native | 0.02365 [0.01749–0.03412] | 125.93 | 188.66 |
| 150,000 | Table fallback | 9.1741 [8.8951–9.2056] | 338.27 | 338.27 |
| 150,000 | Frame-native | 0.03335 [0.02837–0.03442] | 137.37 | 216.77 |
| 2,000,000 | Table fallback | 188.1136 [139.5948–188.7756] | 2,697.77 | 2,697.77 |
| 2,000,000 | Frame-native | 0.15550 [0.14746–0.27259] | 303.46 | 385.57 |

Median input throughput is approximately 14,980 / 16,350 / 10,632 rows/s for
Table fallback and 2.114 / 4.498 / 12.862 million rows/s for native execution.
Raw JSON retains min/median/max throughput and all RSS measurements. These
numbers describe this generated, compressible fixture, not file ingestion,
join-heavy processing, artifact governance or browser-visible performance.

For perspective, the 2M-row native worker took 5.91–9.83 seconds including
interpreter startup and independent verification, while its measured executor
region was 0.147–0.273 seconds. The corresponding Table worker took
145.47–200.46 seconds. Container startup/teardown is yet another recorded
duration. Quoting the execution-only native time as end-to-end user latency
would be incorrect.

## Interpretation and limits

The measured chain shows the intended benefit of removing Python Table
conversion/validation from every transform boundary. It does not isolate each
individual copy, prove linear scaling or imply that every production pipeline
has the same improvement. In particular:

- The Table baseline is the **fallback on the current executor**, not an archived
  Release 1 checkout. Historical scheduling/retention changes are not compared.
- Both fixture source and Parquet sink are identical native benchmark adapters.
  This isolates #121's transforms and avoids production file-source row caps;
  it does not prove that production file-source APIs accept two million rows.
- Only Select/Rename/Filter are measured. No lazy plan, join/aggregate, SQLite
  run recorder, artifact publication/query, preview, HTTP, UI or concurrency
  result is claimed. #35's separate service profile remains available.
- The benchmark explicitly raises only its own retained-data allowance. It is
  not a recommended production limit or a guarantee against pre-allocation
  memory pressure. The 4 GiB container ceiling and 300-second child timeout
  protect the experiment; no maximum capacity or failure threshold was found.
- Variation is visible, particularly in the largest Table timing and short
  native timings. Keep raw ranges and rerun on stakeholder hardware before
  setting acceptance targets. Three observations cannot justify automatic
  tuning or a workstation capacity guarantee.

Decision: retain this reproducible comparison as the Release 2 regression
baseline, with small correctness smoke tests in CI and manually invoked full
trials. Production defaults and code are unchanged by this issue. The later
#148 report can add a lazy candidate and independently versioned comparisons
after its prerequisites merge.

## Local verification — November 29, 2026

All 20 feature tests pass, including nine additional subprocess-argument
rejection cases. Ruff lint/format pass for all 130 configured source/test
files, explicit experiment lint/format passes and strict mypy passes for 130
files; explicit experiment/test checking also passes with namespace-package
bases enabled. All 45 repository-tool tests, release-plan validation,
documentation/link checks (219 Markdown files) and Git whitespace checks pass.

The full backend run recorded 1,206 passed, one expected platform skip and two
logging-test failures: those existing tests used the default SQLite path inside
the read-only source mount. Re-running all four logging tests with
`LPS_METADATA_PATH=/tmp/issue146-logging.sqlite3` passed. That verifies all 1,208
executed test cases across the initial run and focused rerun; it is not claimed
as a single clean full-suite invocation. No application/test change or disabled
check was needed. The native Windows repository checker still flags two
pre-existing Bash wrappers; hosted Linux repository CI remains required.

After measurement, SonarCloud flagged CLI-to-subprocess argument propagation
and two maintainability issues. Revision
`2bd026337a5ec10c9e9c9886b83779628a52712e` returns only fixed allowlisted argument
strings, separates driver orchestration/parity/reporting and simplifies an oracle
conditional. No production code or measured executor/fixture/sink behavior
changed. All 20 focused tests and a fresh two-path 1,000-row Docker smoke pass on
that revision; its separate report records its own hashes. The original 18-run
JSON intentionally preserves the originally measured revision/hashes rather
than falsely relabeling old timings as new measurements. Hosted backend checks
also passed on the initial PR head in a normal writable checkout; the final
revision still requires fresh hosted CI and technical review.

Commands: the reproduction and smoke/type-check commands in the design note,
`python -m pytest -q -p no:cacheprovider`, `python -m pytest tests/test_logging_config.py -q`
with the writable database setting above, `python -m ruff check`,
`python -m ruff format --check`, `python -m mypy`, `python scripts/check_docs.py`,
`python scripts/check_release_plan.py` and
`python -m unittest discover -s scripts/tests -q`.

## Review, stakeholder status and attribution

Planned reviewer `joedaswagger` must leave a technical pre-merge review comment.
Independent review and Taconics demonstration/approval remain pending. The
maintained [Wiki Performance source](../wiki/Performance.md) summarizes these
results; live Wiki publication follows review/merge under the existing Wiki
workflow. No stakeholder signoff or personal learning completion is inferred
from these automated results.

Codex implemented and executed the harness and drafted the report at Karim's
direction. AI-assisted source files carry their declaration; no separate manual
implementation or verification by Karim is asserted.

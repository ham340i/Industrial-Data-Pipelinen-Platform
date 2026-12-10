# Issue #127 verification: compare two runs block by block

Issue: [#127](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/127). Branch: `feature/127-compare-runs`, based on main at `b9ed1ce`. Design: [ADR-0010](../architecture/decisions/ADR-0010-run-comparison.md).

## Acceptance criteria

| Criterion | Evidence |
|---|---|
| `GET /runs/compare?a=&b=` returns per-block duration, rows in/out and state for both runs | `tests/test_run_compare_api.py::test_two_runs_of_one_revision_compare_every_block`, over runs recorded by the real executor; exact changes on fixtures in `tests/test_run_compare.py` |
| Blocks added or removed between revisions are reported, not errors | `test_blocks_added_between_revisions_are_reported_not_errors` (revision 1 against 2, and 2 against 1); position moves and block-type changes in `tests/test_run_compare.py` |
| Runs of different pipelines are rejected with a clear error | `422 runs_not_comparable` in both test files; the message names the fix and repeats no run ID |

## Test requirements from the issue

| Requirement | Tests |
|---|---|
| Unit: failed and missing blocks | A block that started failing, a block skipped after an upstream failure, added, removed and replaced blocks |
| Integration: API over recorded runs | Nine API tests running real pipelines, including a failed run against a fixed one |
| Edge: same run twice | Both files: every change is `0`, or `null` where the value is unknown |
| Edge: unknown run | `404 run_not_found` for `a` and for `b`, and for a run in another workspace |

Other cases: malformed or missing `a` and `b` get `422 validation_error` with guidance, the route is not taken as a run ID by `/{run_id}`, and the response holds no failure text from the run.

## Observed results

Local machine: macOS, Python 3.12, December 6, 2026.

| Command | Result |
|---|---|
| `LPS_METADATA_PATH=<temporary file> python -m pytest -q` | 1603 passed, 10 skipped (33 new: 20 unit, 13 API) |
| `python -m pytest -q tests/test_run_compare.py tests/test_run_compare_api.py tests/test_run_api.py` | 47 passed |
| Coverage of `app/runs/compare.py` | 100% |
| `python -m ruff check`, `python -m ruff format --check`, `python -m mypy` | Clean |

The full suite was run with a temporary metadata file because the default local database had been upgraded by the unmerged #129 branch (migration `0008`). Two logging tests fail on that database on main too; they pass with a fresh one.

**Deliberate breaks.** Six one-line faults were injected into `app/runs/compare.py`: a reversed sign, `0` treated as unknown, matching by position, ignoring the block type, no pipeline check, and `state_changed` always false. The tests caught all six (2 to 6 failures each).

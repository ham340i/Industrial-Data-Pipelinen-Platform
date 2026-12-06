# Issue #129 verification: run schedules in the background and recover after restart

Issue: [#129](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/129). Branch: `feature/129-background-schedule-runner`, based on main at `b9ed1ce`. Design: [ADR-0009](../architecture/decisions/ADR-0009-background-schedule-runner.md).

## Acceptance criteria

| Criterion | Evidence |
|---|---|
| Scheduler loads enabled schedules on startup and shows the next run time | The runner starts in the app lifespan and logs each enabled schedule's next run; the schedule API returns `next_run_at`. `test_schedule_restart.py` restarts the real app and reads the schedule back. |
| Missed runs follow the policy: skip or run once | `test_schedule_due.py` (grace boundary, collapse of many missed runs, re-enable does not reach back); `test_skip_policy_skips_runs_missed_while_stopped`, `test_run_once_policy_runs_one_missed_run_then_resumes_on_time`; restart integration for both policies |
| A run does not start while the previous run of the same pipeline is active | `test_skips_an_occurrence_while_the_previous_run_is_still_going` (fake clock), `test_skips_while_a_manual_run_holds_the_pipeline`; `test_different_pipelines_run_at_the_same_time` shows the rule is per pipeline |
| A failed run does not stop the schedule; failures are logged with the run ID | `test_a_failed_run_is_logged_with_its_run_id_and_the_schedule_continues`, `test_an_unexpected_error_is_logged_by_type_and_the_next_run_still_starts`, `test_a_database_error_during_a_pass_does_not_end_the_dispatcher` |
| Replaces the in-memory Release 1 timer, with existing timer tests migrated | `app/runs/scheduler.py` and the three `/timer` endpoints removed (`test_removed_release_1_timer_endpoints_are_gone`). The timer's 17 tests are replaced by `test_schedule_runner.py`: start, no-overlap, failure logging without exception text, prompt stop, shutdown timeout and drain. The two single-tick integration tests and the two app-shutdown tests now use the runner. |

## Failure cases

Unreadable stored timing (warned once, never run), an unexpected exception whose text contains a path and a password (only the type is logged), a database error during a pass, a pipeline held by a manual run, shutdown while a run is blocked, and a run requested after `stop()`.

## Checking that the tests mean something

Each change below was made on purpose, the tests were run, and the change was reverted. Every one was caught.

| Deliberate bug | Caught by |
|---|---|
| `skip` policy ignored | `test_schedule_due.py` |
| Overlap check removed | `test_skips_an_occurrence_while_the_previous_run_is_still_going` |
| Counting from `last_handled_at` only, so re-enabling reaches back | `test_counts_from_a_later_change_so_disabled_time_is_not_missed` |
| Occurrence never marked handled | `test_runs_a_due_schedule_and_records_it_as_handled` |

## Found while testing

A nested app lifespan (a #152 test restarts the API inside a running test client) left the outer runner's thread alive. Shutdown read the runner from `app.state`, which the inner lifespan had cleared. `app/main.py` now stops the runner its own startup created.

## Found in author review

menaboulus ran the runner and restart tests (21 passed) and reviewed `app/schedules/due.py`. Two problems were found and fixed:

- The comment said a run "less than" 60 seconds late is on time, but the code treats exactly 60 seconds as on time. The comment now says "up to 60 seconds, inclusive".
- A restart with both older missed occurrences and a newer one still on time applied the policy to the oldest. With `skip`, the on-time run was lost. With `run_once`, it ran but was labelled missed. `decide()` now runs an on-time occurrence first. `test_an_on_time_occurrence_runs_even_when_older_ones_were_missed` failed for both policies before the fix. `test_skip_policy_skips_runs_missed_while_stopped` had relied on the old behaviour and now uses an hourly schedule where every occurrence really was missed.

## Observed results

Local machine: macOS, Python 3.12, December 6, 2026.

| Command | Result |
|---|---|
| `python -m pytest -q` | 1588 passed, 10 skipped (41 new) |
| Schedule and execute API tests, run three times to look for timing flakiness | All passed each time |
| Coverage of new modules | `due.py` 100%, `runner.py` 98%, `execution.py` 90% |
| `python -m ruff check`, `python -m ruff format --check`, `python -m mypy` | Clean |
| `check_repository.py`, `check_docs.py`, `check_ai_declarations.py` | Passed |

CI: the checks on [PR #171](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/171).

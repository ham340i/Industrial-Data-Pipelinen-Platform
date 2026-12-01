# Issue #152 verification: stored schedules and next run times

Issue: [#152](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/152). Branch: `feature/152-schedule-storage`, based on main at `d44da12`. Design: [ADR-0007](../architecture/decisions/ADR-0007-persistent-schedules.md).

## Acceptance criteria

| Criterion | Evidence |
|---|---|
| Schedule table with an Alembic migration | `migrations/versions/0007_schedules.py`; upgrade, downgrade and re-upgrade of a populated 0006 database; schema drift check; constraint tests |
| Cron expressions validated with a clear message | 20 refused expressions in `tests/test_schedule_cron.py`, each naming the problem; API codes `invalid_cron_expression`, `cron_never_runs`, `unknown_time_zone` |
| Correct next run across daylight-saving changes | Skipped and repeated hours in Toronto, skipped midnight in Cairo, a shift past midnight in Nuuk, the half-hour change on Lord Howe Island, Samoa's skipped day, and 24 hours at 20-minute steps across both Toronto changes |
| Create, list, update and disable through the API | `tests/test_schedule_api.py`, against real SQLite with a fixed clock, including an API restart |

## Failure cases

Malformed requests, null and unknown fields, duplicate timing, a schedule reached through another project or pipeline, missing resources, and stored timing the host cannot read. Refused updates are checked to leave the schedule unchanged.

## Observed results

Local machine: macOS, Python 3.12, November 28, 2026.

| Command | Result |
|---|---|
| `python -m pytest -q` | 1303 passed, 4 skipped (109 new) |
| `python -m pytest -q tests/test_schedule_cron.py tests/test_schedule_api.py` | 109 passed |
| `PYTHONTZPATH="" python -m pytest -q tests/test_schedule_cron.py` (system zone data hidden, `tzdata` only) | 67 passed |
| `python -m ruff check`, `python -m ruff format --check`, `python -m mypy` | Clean |
| `check_repository.py`, `check_docs.py`, script unit tests | Passed |

**Independent comparison.** 4,000 random expressions and start times in UTC gave the same next run as cronsim, which is not a project dependency. Daylight-saving behavior was not compared, because the rules differ by design.

**Deliberate breaks.** 18 one-line faults were injected into the parser, calculation, API and migration. The tests caught all 18. The first round missed three: two led to new cases, and the third showed a look-ahead step that could not change any result, so it was removed.

**Migration number.** This work first used `0006`. #158 merged its own `0006` first, which left two Alembic heads, so the API could not start and five CI checks failed. The schedules migration is now `0007`, after `0006`. A development database that ran the unmerged `0006` from this branch needs its `schedules` table dropped and its revision set back to `0005` before upgrading.

## ham340i's review of PR #157 at fad0e36

ham340i ran the tests and a separate minute-by-minute check of 535 expressions around clock changes, with no missed or early runs, then requested changes.

| Comment | Outcome |
|---|---|
| 1. Complete the personal AI declaration | Pending; only menaboulus can write it |
| 2. Branch behind main | Updated by merging main. Not rebased, so pushed commit IDs and their review history stay valid |
| 3. `1-5` and `MON-FRI` both saved | Fixed: duplicates are compared by meaning; the typed text is kept |
| 4. Suggest `FRI-SAT,SUN` for `FRI-SUN` | Done for every field; tests check that each suggestion means the same |
| 5. `*/2` as unrestricted | Deliberate; stated in the ADR and tested for both day fields |
| 6. No `problem` when nothing is due | Fixed: `never_runs` |
| 7. `ondelete="RESTRICT"` | Intended; reason in the ADR |
| 8. `missed_run_policy` unused until #129 | Stated in the API documentation and tested |

25 tests were added. 14 faults injected into these changes were all caught. The request-error messages in `app/main.py` moved into a function for a SonarCloud finding; six route messages were compared with the previous code and are identical.

## Not verified

- CI on Linux and Windows, independent review and stakeholder signoff.
- Compose with the new migration; Docker is not installed on this machine.
- Browser end-to-end tests do not apply, because #152 has no user interface.

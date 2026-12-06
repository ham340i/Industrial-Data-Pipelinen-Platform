# menaboulus – Iteration 6

Period / release: Iteration 6, Release 2 (due December 15, 2026).

## Summary

Issue [#129](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/129): stored schedules now run in the background, survive an API restart, apply the missed-run policy, never overlap, and keep going after a failed run. This replaces the Release 1 in-memory timer.

## Engineering Design

[ADR-0009](../architecture/decisions/ADR-0009-background-schedule-runner.md): one dispatcher thread, a stored "last handled" mark for missed runs, at-most-once runs, per-pipeline no-overlap, and the alternatives considered. Drafted by Claude Code.

**My review of the decisions.** Issue #152 let users save schedules, but nothing executed them. The old timer lived only in memory, so a restart stopped every timer until someone started it again. ADR-0009 uses one background thread for all schedules, which keeps the thread count low and gives one place to enforce the same scheduling rules for every pipeline.

The scheduler saves `last_handled_at` to work out which occurrences came due since it last handled the schedule. An occurrence more than 60 seconds late counts as missed. With `skip`, missed occurrences are discarded; with `run_once`, one catch-up run happens even if 50 were missed.

The scheduler records an occurrence as handled before starting the pipeline. This prevents a restart from running the same occurrence again after a crash, but a crash between recording and starting can lose that run. If the pipeline is already running, the occurrence is skipped. The ADR rejects APScheduler because it would manage job storage and execution itself, duplicating our run recording, revision choice and no-overlap rule; one thread per schedule, because the thread count would grow with every schedule; and waiting for a busy pipeline, because delayed runs would build up.

**My assessment.** I agree with using one scheduler thread and skipping occurrences when the pipeline is busy. I would question whether `skip` should be the default. If an hourly pipeline refreshes a report and the laptop slept overnight, `run_once` brings it up to date with one run, which may be what most users expect. Skipped runs are only logged today; #153 should show them in the workbench.

## Implementation

`app/schedules/runner.py`, `app/schedules/due.py`, `app/schedules/execution.py`, migration `0008`, the runner start and stop in `app/main.py`, and the removal of `app/runs/scheduler.py` and the `/timer` endpoints.

## Issues

- [#129](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/129) (primary owner)

## Pull Requests

- [PR #171](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/171) (author), review requested from aboudka2003.

## Commits

On `feature/129-background-schedule-runner`, each referencing #129.

## Tests

41 new backend tests, including a restart of the real app. Commands, results and limits: [verification record](../testing/issue-129-schedule-runner.md), [PR #171](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/171).

## Reviews

- [PR #165](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/165) (#135, aboudka2003's PostgreSQL connections): six inline comments on December 1, approved on December 2. I ran the tests and tried the connection flow against a fake PostgreSQL server, and found that with `sslmode="disable"` the server could request cleartext authentication and receive the full password. I suggested `require_auth="scram-sha-256"`, which was added; when I reran my experiments on the updated commit (`c92e870`) the fix held, so I approved it.
- [PR #161](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/161) (#146, karimikhaeil's benchmarks): approved on December 2 without a written comment. I read the benchmark results and checked that the PR only added benchmark scripts, tests and documentation. I also checked that both engine paths ran the same pipeline and that the benchmark verified their Parquet outputs matched. That mattered to me because the speed comparison is only meaningful if both paths produce the same result.

## What I Learned

I learned that when the scheduler saves its progress decides what happens after a crash. Saving `last_handled_at` before starting the pipeline prevents a restart from running the same occurrence twice, but if the app crashes after saving and before launching, that run is lost. I hadn't considered this trade-off before.

I also learned why a run must use a saved version of the pipeline. It clicked when I pictured editing a pipeline and immediately hitting Start: saving first adds a step, but it ensures the run uses the changes I just made. In #129 the same rule applies to schedules: each scheduled run starts the latest saved revision, so an unsaved edit is never picked up by a schedule.

## AI Assistance

Tool: Claude Code. AI contribution: 50% or more AI-generated.
Generated work: the design draft, implementation, tests and documentation, and the checks listed in the verification record.
Claude Code also helped structure this record.

**My decisions.** I chose to remove the old timer completely, include the AI disclosure in the commit messages, submit one ready-for-review PR, and request Kabany (aboudka2003) as reviewer.

**My verification.** I ran `python -m pytest tests/test_schedule_runner.py tests/test_schedule_restart.py -v` from the repository root: 21 passed. Reviewing `app/schedules/due.py`, I found that the comment said a run "less than" 60 seconds late is on time while the code treats exactly 60 seconds as on time, and I asked whether a restart with both an older missed occurrence and a newer on-time one was handled. It was not: with `skip`, the on-time run was lost. Both were fixed, with a regression test that failed before the fix, and I reviewed the fix and re-ran the schedule tests, which passed.

## Evidence Links

[ADR-0009](../architecture/decisions/ADR-0009-background-schedule-runner.md), [verification record](../testing/issue-129-schedule-runner.md).

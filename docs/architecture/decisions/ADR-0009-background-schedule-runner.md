# ADR-0009: Background schedule runner

- Status: Proposed, pending review
- Date: 2026-12-06
- Related issues: [#129](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/129), building on [#152](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/152) ([ADR-0007](ADR-0007-persistent-schedules.md)); [#153](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/153) adds the workbench screens

## Context

#152 stores cron schedules but nothing runs them. The Release 1 timer (#29) runs a pipeline on an interval, but only in memory: a restart loses it. #129 must run stored schedules, survive a restart, apply the missed-run policy (`skip` or `run_once`), never overlap two runs of one pipeline, keep a schedule going after a failed run, and replace the Release 1 timer.

## Decision

**One dispatcher thread** (`app/schedules/runner.py`) reads the enabled schedules on every pass, starts what is due, then sleeps until the earliest next occurrence, at most 60 seconds. The schedule API wakes it after a create or update. Each run starts on its own worker thread, so a slow pipeline never delays another pipeline's schedule.

**When something is due** is a pure function (`app/schedules/due.py`) of the schedule, the time it counts from, and the current time. An occurrence up to 60 seconds late is on time and always runs, even when older ones were missed. If none is on time, the older ones were missed: `skip` records them as handled without running, and `run_once` runs once however many were missed.

**Missed runs are found with a stored mark.** Migration `0008` adds `schedules.last_handled_at`, as ADR-0007 anticipated. A schedule counts from the later of `last_handled_at` and `updated_at`. Because of `updated_at`, re-enabling a schedule, or changing its timing, does not treat the time it was disabled as missed.

**At most once.** The occurrence is marked handled before its run starts. If the process dies mid-run, startup recovery (#27) closes the run as interrupted, and the occurrence is not run again.

**No overlap.** One worker at most per pipeline. A scheduled run also takes the pipeline's storage lock without waiting, and that lock is the one manual runs and folder renames hold. A busy pipeline skips that occurrence and logs it.

**The latest saved revision** runs, because schedules belong to a pipeline, not a revision (ADR-0007).

**Failures** are recorded as failed runs and logged with the run ID. The schedule continues. `execute_revision` accepts an optional `run_id` so the runner knows it before the run starts.

**Shutdown** keeps the Release 1 rules from #34. `stop()` cancels runs in flight, waits against one deadline, and raises `ScheduleShutdownTimedOut` instead of pretending unfinished runs stopped. The app then keeps the database open.

**The Release 1 timer is removed:** `app/runs/scheduler.py` and the `/timer`, `/timer/start` and `/timer/stop` endpoints. The workbench never called them. The `trigger.timer` block stays, so pipelines saved in Release 1 remain valid, but its interval no longer starts runs.

## Alternatives

- **One thread per schedule**, like the Release 1 timer. Threads would grow with schedules, and no-overlap would have to be coordinated across them.
- **APScheduler.** Already rejected in ADR-0007: it owns job storage and execution, which would duplicate run recording, revision choice and the no-overlap rule.
- **Find missed runs from the runs table.** Runs link to a revision, not a schedule, and manual runs are mixed in.
- **Wait for a busy pipeline instead of skipping.** Runs would queue behind a slow one and start late, possibly many at once.
- **Keep the `/timer` endpoints on top of the new runner.** Two ways to schedule the same thing, with an interval model cron cannot always express, for endpoints nothing uses.

## Consequences

- Schedules survive restarts. #153 can show the next run from the existing schedule API.
- Anyone calling the `/timer` endpoints directly gets 404/405 and must create a schedule instead. Pipelines with a `trigger.timer` node still save, validate and run manually.
- A change made directly in the database, outside the API, is noticed within 60 seconds.
- Renaming a pipeline is refused only while a run is active, because there is no separate timer state any more.

## Risks

- **A run longer than its interval** skips occurrences instead of piling up. This is intended, and each skip is logged.
- **A dispatcher woken more than 60 seconds late** (a suspended laptop, for example) treats the occurrence as missed and applies the policy. With `skip`, that run does not happen.
- **One API process only.** Two processes on the same database would both run schedules. The product runs one local API, as in ADR-0002.

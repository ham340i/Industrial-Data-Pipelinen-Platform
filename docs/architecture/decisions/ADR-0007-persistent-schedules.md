# ADR-0007: Persistent cron schedules

- Status: Proposed, pending review by ham340i
- Date: 2026-11-28
- Related issues: [#152](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/152), then [#129](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/129) (runs them) and [#153](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/153) (workbench)

## Context

The Release 1 timer keeps an interval in memory and forgets it on restart. Release 2 needs a schedule that is stored, uses calendar times, and can say exactly when it runs next. This decision covers storage and calculation only. Nothing in #152 starts a run.

## Decision

**Storage.** Migration `0007` adds `schedules`: pipeline, cron expression, IANA time zone, enabled, missed-run policy (`skip` or `run_once`), and created and updated times. A pipeline may have several schedules, but the same timing and zone only once, because two identical schedules would start the pipeline twice at the same moment. `MON-FRI` and `1-5` count as the same timing: the API compares the expanded values while it holds SQLite's write lock. The database constraint on the text is a backstop. The text is stored as typed, so the workbench can show `MON-FRI`.

**Cron.** Five fields, parsed in `app/schedules/cron.py`: `*`, numbers, ranges, steps, lists, and English month and weekday names. Expressions are stored in upper case with single spaces. A range that runs backwards, such as `FRI-SUN`, is refused with a suggestion (`FRI-SAT,SUN`). When both day fields are restricted, either one matching is enough, as in standard cron. A day field that starts with `*`, including `*/2`, does not count as restricted, so then both fields must match. This is a deliberate choice to follow Vixie cron, and tests pin it for both fields. An expression that never matches a date, such as 31 February, is refused.

**Daylight saving.** Fields are local wall-clock time.

| Case | Rule | Example, America/Toronto |
|---|---|---|
| Local time is skipped | Run shifted forward by the jump | `30 2 * * *` on 8 March 2026 runs at 03:30 EDT |
| Local time repeats, fixed hours | Run once, at the first occurrence | `30 1 * * *` on 1 November 2026 runs at 01:30 EDT only |
| Local time repeats, every hour covered | Run at both occurrences | `*/20 * * * *` keeps running every 20 minutes |

**Next run is calculated when read.** It is returned in UTC and in the schedule's zone, and is null while disabled.

**Time zone data.** `tzdata` is a runtime dependency because Windows has no system copy. A name is checked against the known list before `ZoneInfo` sees it, because `ZoneInfo` turns names into file paths.

## Alternatives

- **croniter or cronsim.** Less code, but each brings its own daylight-saving rules, and we need to state and test ours. cronsim was used outside the repository to check our results; see the [verification record](../../testing/issue-152-schedules.md).
- **APScheduler.** It also owns execution and job storage, which #129 has to integrate with run recording, pipeline revisions and the no-overlap rule.
- **Storing `next_run_at`.** Nothing advances it until #129 exists, so it would go stale.
- **Skipping a local time that does not exist.** A daily 02:30 report would silently lose one day a year.

## Consequences

- #129 can load schedules at startup. It will need its own record of the last handled run to detect missed runs; that is a new column, not a change to these ones. `updated_at` marks when a schedule last changed.
- `ondelete="RESTRICT"` is intended. A pipeline with schedules cannot be deleted, like one with revisions. No pipeline deletion exists today; whoever adds it decides whether schedules are removed first.
- `missed_run_policy` is stored only. Nothing acts on it until #129, and the API documentation says so.
- The API has no delete. Disabling keeps the record.
- Schedules point to a pipeline, not a revision. #129 decides which revision runs.

## Risks

- **Time zone data differs between hosts.** A stored zone may be missing after a move. The list then reports `timing_unavailable` for that schedule and keeps the others readable. It can still be disabled. A readable expression with no future date is reported as `never_runs`.
- **Equivalent schedules can still be written through zone aliases.** `US/Eastern` and `America/Toronto` are compared by name only.
- **Time zone rules change by law.** Calculating on read picks up new rules when `tzdata` is upgraded.

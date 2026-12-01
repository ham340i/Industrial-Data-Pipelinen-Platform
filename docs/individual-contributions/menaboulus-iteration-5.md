# menaboulus – Iteration 5

Period / release: Iteration 5, Release 2 (due December 1, 2026).

## Summary

Issue [#152](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/152): stored cron schedules with next run times that stay correct across daylight-saving changes.

## Engineering Design

[ADR-0007](../architecture/decisions/ADR-0007-persistent-schedules.md): storage, cron rules, daylight-saving rules and the alternatives considered. Drafted by Claude Code; my review of these decisions is pending.

## Implementation

`app/schedules/`, `app/schemas/schedules.py`, the `Schedule` model, migration `0007`, and the request-error message in `app/main.py`.

## Issues

- [#152](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/152) (primary owner)

## Pull Requests

- [PR #157](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/157) (author), review requested from ham340i.

## Commits

On `feature/152-schedule-storage`, each referencing #152.

## Tests

109 new backend tests. Commands, results and limits: [verification record](../testing/issue-152-schedules.md).

## Reviews

- [PR #132](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/132) (#121): planned reviewer. To be completed by menaboulus with what was checked.

## What I Learned

To be completed by menaboulus.

## AI Assistance

Tool: Claude Code. AI contribution: 50% or more AI-generated.
Generated work: the design draft, implementation, tests and documentation, and the checks listed in the verification record.
My own design, changes and verification: to be completed by menaboulus.

## Evidence Links

[ADR-0007](../architecture/decisions/ADR-0007-persistent-schedules.md), [verification record](../testing/issue-152-schedules.md), [PR #157](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/157).

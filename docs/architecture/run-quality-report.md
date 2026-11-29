# Run quality report (#141)

`GET /api/v1/runs/{run_id}/quality` reads the outcomes recorded by the
[#125 rules block](column-quality-rules.md) from the selected run's immutable
revision. It checks the same workspace visibility as run details and sorts by
execution node position and then rule position. Older runs and runs that
stopped before a rule could run return an empty results list.

The workbench reads the dedicated report after a run containing a rules block
reaches a terminal state. The monitor distinguishes
passed, warning and failed checks with text. An absent result leaves the
quality outcome unknown, including when the overall run succeeded or failed.

Samples contain only the positions stored by the rules block. The API returns
zero-based positions, and the workbench displays one-based input row numbers.
The positions apply to the table received by the specific block. The API uses
the run-log redactor on display labels and limits samples to row positions.
Numeric node and rule positions provide stable row
identity even when multiple labels redact to the same text.

## Alternatives

- Embedding the full report in run details would repeat it on every poll.
- Deriving the report from log messages would couple a typed contract to
  redacted display text and make result counts harder to verify.
- Inspecting source files after a run would show current input rather than
  the original rule evidence.

## Verification

Exercise real API runs with warning and failure dispositions, ordered results,
bounded samples, workspace isolation and redacted labels. Component tests
cover textual states and stale responses. A standalone browser run exercises
a saved rule and verifies the report after execution.

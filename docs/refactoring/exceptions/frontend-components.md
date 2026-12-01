# Frontend component size and complexity exceptions

Updated November 30, 2026 for issue #143. The original Release 1 record was made
November 17 for issue #36. Measurements use ESLint complexity and
max-lines-per-function, excluding tests, blank lines and comments.

## Resolved in local issue #143 work

The seven targeted control areas and all their extracted hooks/components now
meet complexity 15 and function length 50 without exceptions. Scope is enforced
by frontend/eslint.config.js. This replaces the earlier broad markup-size
justification for these files.

| Function | Starting complexity | Current complexity |
|---|---|---|
| RunControls | 40 | 1 |
| PipelineControls | 25 | 1 |
| perform (pipeline request) | 16 | 8 |
| WorkspaceSettings | 24 | 2 |
| RunMonitor | 20 | 2 |
| Projects | 17 | 2 |
| Session, now PreviewSession | 17 | 5 |
| BlockCard | 16 | 12 |

Longer siblings including GraphCanvas, preview Results, Controls and PreviewPanel
were also split. Across the scoped modules the maximum complexity is 12 and the
maximum measured function length is 47. See the
[design](../../design/issue-143-frontend-controls.md) and
[verification](../../testing/issue-143-frontend-controls.md).

## Remaining exceptions outside the control refactor

These are current measurements of previously documented areas. They remain
outside issue #143's lint scope and are not claimed resolved.

| File | Function | Lines | Complexity |
|---|---|---|---|
| App.tsx | HealthStatus, Overview, App | 52, 68, 196 | Each within 15 |
| ValidationPanel.tsx | ValidationPanel | 114 | Within 15 |
| configuration/BlockConfigPanel.tsx | StructuredField, ConfigForm, BlockConfigPanel | 73, 249, 61 | Parent functions within 15 |
| configuration/BlockConfigPanel.tsx | ConfigForm inner field renderer | 135 | 28 |

The line-size exception retains a single cohesive labelled form or shell layout
where the body is predominantly declarative JSX. It is not a complexity exemption.
The configuration field renderer still mixes responsibilities and requires its
own bounded refactor. The original Release 1 decision deferred it to protect the
release workflow; that historical decision does not establish current acceptance.

Do not extend these exceptions to new functions. Future changes should split
coherent responsibilities or document a specific adjacent exception, including
its affected function, reason, contributor and review link. No new source file
added for #143 exceeds the 500-line source-file guideline. Human review and CI of
this local resolution remain pending.

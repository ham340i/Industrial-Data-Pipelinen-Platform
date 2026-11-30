# Frontend control responsibilities (#143)

Status: implemented locally; independent review and CI pending.

## Problem and approach

The run, pipeline, workspace, project, preview and canvas controls combine request
coordination with conditional rendering. Extract domain hooks for asynchronous
coordination, pure predicates for derived decisions and components for coherent
parts of each view. Preserve existing public component exports and API contracts.
Every extracted function must have complexity at most 15; functions above 50
nonblank, noncomment lines require an adjacent, specific exception.

Alternatives considered: moving entire components into hooks only relocates the
complexity; splitting arbitrary JSX fragments obscures layout; a generic request
controller adds indirection across domains with different lifecycle requirements.
Domain hooks and named view sections keep the existing React, TanStack Query and
Zustand responsibilities visible.

## Ownership and lifecycle

| Area | Coordination | Presentation |
|---|---|---|
| Execution | Local attempt identity, saved revision, busy state and run-detail polling | Execution actions, request errors and evidence |
| Pipelines | Save/copy/open operations, generation checks and list invalidation | Action bar and saved-pipeline list |
| Workspace | Ordered query cancellation, cache removal, draft retention and refresh | Folder controls and separate save/refresh feedback |
| Run history | Polling, explicit selection, pagination and coordinated refresh | History feedback, paging and selection |
| Projects | Creation mutation and workspace-scoped listing | Creation form, cards and pages |
| Preview | Existing usePreview hook and full request identity | Actions, structured errors and sample/schema/null views |
| Canvas | Existing editor and diagnostic derivation | Block ports, diagnostics and library |

Fresh editor-store reads at action boundaries and existing project, pipeline,
generation, revision and semantic comparisons remain authoritative. Late replies
must not update a different draft. Keep preview aborts and React session keys,
run polling intervals, result-read retries, configuration eligibility and focus
restoration. Preview rows remain ephemeral and uncached. No new logging of paths,
rows or raw server responses is introduced.

## Workspace baseline

The starting checkout b51bd93 predates PR #119. Its routes remount when the first
workspace setting arrives, losing early input. Apply the reviewed distinction
between initial loading and an actual switch: adopt the first value without
swapping drafts; increment workspaceEpoch only for later switches. Preserve those
fields during editor resets that keep the workspace, and re-read project selection
when the workspace becomes known. Add delayed-setting regression coverage.

## Verification and delivery

Retain existing component and browser assertions. Verify focused tests after each
extraction, then frontend lint/format/types/tests/build, shell, standalone (dev and
preview), release and Compose browser coverage where the local environment allows.
Record exact outcomes and limitations in docs/testing/issue-143-frontend-controls.md.
Scope ESLint complexity and length enforcement to the affected modules; unrelated
Release 1 exceptions remain tracked separately. Update frontend architecture,
exception and contribution records without claiming external acceptance.

AI contribution: this design and the implementation are assisted by OpenAI Codex;
human technical review is pending.

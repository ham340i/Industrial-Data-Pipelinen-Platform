# ADR-0010: Compare two runs block by block

- Status: Proposed, pending review by joedaswagger
- Date: 2026-12-06
- Related issues: [#127](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/127), then [#147](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/147) (duration trends and slow-run flag in the UI)

## Context

Release 2 feature F7 lets a data integrator compare two runs of the same pipeline to see which step got slower or started dropping rows. Run telemetry (#27) already stores each block's state, duration and rows in and out, so this decision is only about how two runs are lined up and what the response reports. The two runs can come from different revisions, so blocks can be added, removed or moved between them.

## Decision

**Match blocks by node ID and block type.** A node keeps its ID when the user inserts blocks before it, so its position can change while it is still the same step. If a node's block type changed (for example, a sink replaced by a transform under the same ID), it is a different step: it is reported as one block removed and one added, never as a slower version of the old block.

**Report every block, in a fixed order.** Blocks in run B come first, in B's pipeline order, marked `both` or `added`. Blocks only in run A follow, in A's order, marked `removed`. The side that lacks the block is `null`. Added and removed blocks are part of the answer, not errors.

**Changes are B minus A, and unknown is not zero.** For each shared block the response gives `duration_change_ms`, `rows_in_change` and `rows_out_change`, plus `state_changed`. A change is `null` when either value is unknown, such as a block that was skipped after an upstream failure. This follows the telemetry rule that `0` is a measured value. The run level has the same changes for total duration and row count.

**Endpoint.** `GET /api/v1/runs/compare?a=&b=` returns both run summaries and the block rows. Runs of different pipelines are refused with `422 runs_not_comparable`. An unknown run, or a run in another workspace, is `404 run_not_found`; the two cannot be told apart. The same run may be passed twice, and every change is then `0` or `null`.

**Pure comparison logic.** `app/runs/compare.py` takes summaries and block results and has no database or HTTP code, so tests can build any case directly. The route only loads the two runs and calls it.

## Alternatives

- **Match by position.** Simple, but inserting one block would make every later block look like a different step with a large change.
- **Match by node ID only.** It would compare a replaced block's timing against the block it replaced, which is misleading.
- **Refuse runs of different revisions.** Safer, but comparing before and after a change to the pipeline is the main reason to compare runs.
- **Return only the blocks that changed.** Smaller, but the UI in #147 needs the full table, and deciding what counts as "changed" belongs to the UI.

## Consequences

- #147 can show the comparison as a table without computing anything itself.
- The response carries no error text or event messages, so a comparison cannot expose more than run detail already does.
- Duration changes come from `time.monotonic()` per run, so they include noise from the machine. No threshold is applied here; the slow-run flag in #147 decides what is significant.

## Risks

- **Reused node IDs.** If the builder ever reuses a deleted node's ID for a new block of the same type, the two would be compared as one step. The builder generates new IDs today; nothing here enforces it.

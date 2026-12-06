# Run telemetry: issue #27

Durable run and block evidence, stored in the local SQLite metadata database,
so an operator can work out what happened after a run finishes or the process
stops.

## Components

| Module | Responsibility |
|---|---|
| `app/runs/service.py` | `execute_revision(db, executor, revision_id)` loads an immutable revision, runs it and returns `RunOutcome(run_id, state, context)`. Trigger/execute APIs (#29) call this; it exposes no HTTP route. |
| `app/runs/recorder.py` | `RunRecorder` persists executor `on_state` callbacks. `recover_interrupted` closes runs a previous process left unfinished. |
| `app/runs/redaction.py` | Masks credentials, bearer tokens, URL user info and absolute paths, then bounds text to 512 characters. |
| `app/runs/api.py` | Read-only `GET /api/v1/runs`, `GET /api/v1/runs/{run_id}` and `GET /api/v1/runs/compare` (#127). |
| `app/runs/compare.py` | Pure block-by-block comparison of two runs of one pipeline (#127, [ADR-0010](decisions/ADR-0010-run-comparison.md)). |
| `migrations/versions/0002_run_telemetry.py` | Adds run duration/error columns plus the `run_blocks` and `run_events` tables. |

```text
execute_revision ──▶ Executor.execute(on_state=recorder.on_state)
                         │ each state transition (own short write transaction)
                         ▼
                 runs / run_blocks / run_events  ◀── recover_interrupted (startup)
                         ▲
                 recorder.finish(context)  — reconciles final block evidence
                         │
          GET /api/v1/runs, GET /api/v1/runs/{id}
```

## Design decisions

- **Live writes plus a final reconcile.** Each transition is committed as it
  happens, so a crash leaves a `running` row instead of nothing. `finish` then
  overwrites block states, counts and errors with the executor's result, which
  is authoritative. This repairs any live write that failed: the executor
  ignores callback errors, so the recorder logs them at `WARNING`.
- **Truthful terminal state.** At API startup, `recover_interrupted` moves
  `queued`/`running` runs to `failed` with code `interrupted`, fails running
  blocks and skips queued ones. An unexpected executor exception (including
  `KeyboardInterrupt`) gets code `execution_failed`. Nothing is ever reported
  as succeeded unless the executor completed it.
- **Invalid pipelines create no run.** The executor validates before its first
  callback, and the run row is created on that first callback.
- **Unknown is not zero.** `rows_in`/`rows_out` are `NULL` when a block did not
  complete or produced no tabular output (for example, a sink's `rows_out`). A
  measured empty table is stored as `0`. A run's `row_count` is the sum over leaf
  nodes (sinks count rows received, other leaves count rows produced), and it is
  `NULL` if any leaf did not complete.
- **Monotonic durations.** `duration_ms` comes from `time.monotonic()`, which
  can be injected for tests. `started_at`/`ended_at` are wall-clock UTC for
  display only.
- **Root cause first.** A run's `error` is the first direct failure in
  topological order. Downstream `dependency_failed` skips are symptoms.
- **Cancelled vs failed.** If the caller's `Cancellation` token was cancelled,
  the run is stored as `cancelled`. The executor itself reports `failed`.
- **No datasets in metadata.** Events store fixed messages and codes only, such
  as `Node n1 failed` or `Block csv.read@1 started`. Failure reasons pass
  through `redact` before storage.

Alternatives considered: a single write when the run finishes was simpler, but
a crash would leave no evidence. A separate log file was rejected because it
would split one run's evidence across two stores with no transactional link.

## API contract (`schema_version: 1`)

`GET /api/v1/runs?project_id=&pipeline_id=&state=&offset=0&limit=20`
returns `{items, total, offset, limit}`, newest first. `limit` must be 1–100.

`GET /api/v1/runs/{run_id}` returns a summary plus:

- `blocks`: `position`, `node_id`, `block_id`, `block_version`, `state`
  (`queued|running|completed|failed|skipped`), timestamps, `duration_ms`,
  `rows_in`, `rows_out`, `error {code, reason}`
- `events`: `sequence`, `created_at`, `level` (`info|warning|error`),
  `node_id`, `kind` (`state|block`), `code`, `message`
- `outputs`: artifact links from `output_endpoints` for this run only. Sinks
  registering artifacts is #28.

Summary fields: `id`, `project_id`, `pipeline_id`, `pipeline_revision_id`,
`revision`, `state` (`queued|running|succeeded|failed|cancelled`),
`created_at`, `started_at`, `ended_at`, `duration_ms`, `row_count`, `error`.

Errors use the standard envelope: `404 run_not_found`, and `422
validation_error` for a malformed UUID, state or page bounds.

### Comparing two runs (#127)

`GET /api/v1/runs/compare?a=<run id>&b=<run id>` compares run B against run A.
Both must be runs of the same pipeline, possibly of different revisions. See
[ADR-0010](decisions/ADR-0010-run-comparison.md) for how blocks are matched.

```json
{
  "schema_version": 1,
  "pipeline_id": "…",
  "a": { "id": "…", "revision": 1, "state": "succeeded", "duration_ms": 1000, "row_count": 500, "…": "…" },
  "b": { "id": "…", "revision": 2, "state": "succeeded", "duration_ms": 1600, "row_count": 450, "…": "…" },
  "duration_change_ms": 600,
  "row_count_change": -50,
  "blocks": [
    {
      "node_id": "filter",
      "presence": "both",
      "a": { "position": 1, "block_id": "filter", "block_version": "1", "state": "completed", "duration_ms": 40, "rows_in": 500, "rows_out": 500 },
      "b": { "position": 1, "block_id": "filter", "block_version": "1", "state": "completed", "duration_ms": 90, "rows_in": 500, "rows_out": 450 },
      "duration_change_ms": 50,
      "rows_in_change": 0,
      "rows_out_change": -50,
      "state_changed": false
    }
  ]
}
```

- `a` and `b` are run summaries with the fields above.
- `presence` is `both`, `added` (only in B; `a` is `null`) or `removed` (only
  in A; `b` is `null`). Blocks in B come first in B's order, then removed ones.
- Every change is B minus A, and `null` when either value is unknown or the
  block is in one run only. `state_changed` is `false` unless both runs have
  the block in different states.
- Errors: `404 run_not_found` for an unknown run or one in another workspace,
  `422 runs_not_comparable` for runs of different pipelines, and `422
  validation_error` when `a` or `b` is missing or not a UUID.

## Limits

Issue #34 extends unexpected-failure handling through final reconciliation and
commit. Recorder creation and event sequence bookkeeping follow committed
transactions; rollback restores the sequence for retry. A failed finalization
attempts to close existing evidence as failed in a fresh transaction. Failure of
that recovery preserves the original exception and leaves startup recovery to
close unfinished records once storage is available. No success outcome returns
before the final commit. See [failure boundaries](execution-failure-recovery.md)
and [verification](../testing/issue-34-execution-failures.md).

One local process per metadata file. Recovery assumes no other live process is
writing runs. The project has no retention or pruning policy for run history
yet. UI views of this data come with the Iteration 4 workflow.

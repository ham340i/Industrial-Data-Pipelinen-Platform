# PostgreSQL source (#123)

`source.postgres` v1 reads a table or a single SELECT into the existing typed
pipeline. It supports bounded draft preview and saved-revision execution.
The dedicated builder form/secret-reference picker remains #136; configure
this backend contract through pipeline JSON until that UI is delivered.

## Configure

Set the referenced secret in the **API process** environment. Never put its
value in a pipeline, request, query, screenshot or GitHub comment. The reference
is portable; a different machine must provision its own environment variable.
See [connection setup](postgres-connections.md) for TLS, SCRAM and trusted-client
requirements. This feature reuses that connection policy.

Example node configuration (synthetic host and identifiers):

```json
{
  "connection": {
    "host": "plant-db.example.invalid",
    "port": 5432,
    "database": "manufacturing",
    "user": "pipeline_reader",
    "secret_ref": "env:LPS_SECRET_PLANT_DB",
    "sslmode": "verify-full"
  },
  "mode": "query",
  "query": "SELECT machine_id, temperature, measured_at FROM public.readings ORDER BY measured_at",
  "max_rows": 100000,
  "max_cells": 1000000,
  "max_bytes": 16777216,
  "statement_timeout_ms": 2000
}
```

Use `mode: "table"`, `schema_name` (default `public`) and `table_name` to read
a table, omitting `query`. Names are quoted as separate SQL identifiers.
Table scan order is unspecified; use a query with ORDER BY for reproducible samples.
Query mode requires a SELECT and no table name. Read-only WITH/UNION queries
are supported; modifying CTEs, INTO, locking clauses, other statements and
multiple statements are rejected during configuration validation, before
connecting. Comments and quoted strings are parsed, not searched with regexes.
The validated AST is regenerated as PostgreSQL SQL with comments removed.

## Limits and types

Execution fails the source if its result exceeds a configured row/cell/byte
budget; dependent sinks do not run. It never quietly publishes a truncated
table. `max_rows` is at most 100,000, `max_cells` at most 1,000,000 and
`max_bytes` at most 64 MiB. A named cursor and outer LIMIT bound fetching to the
effective cap plus one sentinel, with batches of at most 128 rows.

Preview additionally respects requested row/cell limits, a 512 KiB decoded
sample budget and 4,096 characters per field. Set the cell budget to hold the
widest upstream row, including source columns later removed by Select Columns.
Preview reports a leading sample,
whether a sentinel proved truncation, and an observed full count only when the
result was exhausted. It does not issue COUNT(*) or evaluate sinks/timers.
Use the existing `POST /api/v1/projects/{id}/pipelines/preview` contract and
select the `table` output of the source or an approved downstream transform.

| PostgreSQL result | Pipeline type | Conversion |
|---|---|---|
| smallint, integer, bigint | integer | Signed Int64, exact |
| boolean | boolean | Exact |
| real, double precision | number | Finite Float64 |
| numeric/decimal | string | Exact decimal representation, including scale |
| text, varchar, char, name | string | Text |
| date, time, timestamp, timestamptz, timetz | string | ISO 8601; timestamptz normalized to UTC, timetz offset retained |
| UUID | string | Canonical UUID |
| NULL | Declared result type | NULL remains NULL |
| bytea, JSON/JSONB, arrays, composites, other OIDs | Error | Names the column; explicitly cast to text if wanted |

Result metadata determines types even for empty/all-NULL data. Nullability is
conservative because PostgreSQL expression descriptions do not prove NOT NULL.
Require 1–128 unique, nonblank, printable column aliases of at most 128 characters.
NUMERIC values must be explicitly converted if a later arithmetic block needs
floating-point data; that conversion is a deliberate precision decision.

The server statement timeout defaults to 2,000 ms and can be set to 1–30,000 ms.
Preview clamps it to 2,000 ms. A separate driver deadline bounds post-login I/O
to that timeout plus one second, even if a SELECT changes a server setting.
Connection establishment uses #135's five-second libpq timeout; DNS/multiple
address limitations still apply. Cancellation is checked between reads.
Sessions are closed without committing after success and failure.

## Failures and operation

Authentication, network, TLS, missing database, unavailable secret, server
capacity and timeout failures produce fixed actionable block errors. Query
rejection uses `postgres_query_error`; result budgets use `postgres_row_limit`
or `postgres_read_limit`; unsupported columns use `postgres_unsupported_type`
or `postgres_value_error` with the column identified. No raw SQL, exception
text, connection settings, password or row values are logged. Up to four source
reads run per API process; further reads receive `postgres_busy`. There is no
automatic retry in this issue; #137 owns recovery policy.

Pipeline writes, manual execution, timer starts and previews reject untrusted
browser origins. Trusted local callers can choose a destination. Keep the API
single-user and loopback-only; provision an operator-approved database host,
least-privilege SELECT role and trusted CA. SELECT/read-only mode does not
sandbox callable functions; revoke unnecessary function privileges. Decoded
byte checks occur after a bounded fetch and cannot prevent allocation of one
oversized wire value. Hard memory isolation is separate work.

## Example use case and acceptance

A plant engineer reads a bounded set of machine measurements from PostgreSQL,
previews `machine_id` and the exact NUMERIC readings, then writes a governed
Parquet output. A query exceeding its row budget fails before the output exists.
The real-service HTTP test exercises source → Select Columns → Parquet →
artifact query with synthetic data.

[Design and alternatives](design/issue-123-postgres-source.md) and
[verification](testing/issue-123-postgres-source.md) record evidence and limits.
Independent review by @adamoug, personal student verification and Taconics
sign-off remain pending. AI assistance: OpenAI Codex.

# PostgreSQL source design (#123)

Status: implementation in progress; stakeholder sign-off and independent review
pending. Origin: [issue #123](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/123),
Release 2 scope F3 and Iteration 6 plan. AI assistance: OpenAI Codex.

## Boundaries and alternatives

Reuse #135's validated connection settings, environment-only secret resolution,
SCRAM requirement, environment conflict checks, driver deadline and fixed error
classification. Register a separate `source.postgres` v1 block; preserve SQLite.
The block delegates SQL validation, type conversion and reading to `app/sources`.
Add it explicitly to the audited preview policy and test the actual HTTP preview
and saved-revision executor, including downstream output refusal on failure.

Regex-only SQL checks cannot correctly classify PostgreSQL comments, dollar
quotes or data-modifying CTEs. Use SQLGlot's PostgreSQL AST, reject multiple
statements, non-SELECT roots, modifying descendants, SELECT INTO and row locks,
then execute regenerated PostgreSQL SQL with comments removed. This couples
validation to the SQL actually sent. Unsupported syntax fails closed.
SQLGlot is MIT-licensed and pure Python. The alternative pglast exposes a native
PostgreSQL AST but its GPLv3-or-later licensing adds a distribution decision to a
repository with no selected license. DuckDB's PostgreSQL extension would add
extension loading and another secret/error lifetime; keep the existing psycopg
driver instead. Pin SQLGlot and its hashes without refreshing unrelated locks.

Sources: [SQLGlot API](https://sqlglot.com/sqlglot.html),
[SQLGlot license](https://github.com/tobymao/sqlglot/blob/main/LICENSE),
[pglast licensing](https://github.com/lelit/pglast/issues/9),
[psycopg server cursors](https://www.psycopg.org/psycopg3/docs/advanced/cursors.html),
[PostgreSQL read-only transactions](https://www.postgresql.org/docs/17/sql-set-transaction.html).

## Read contract and budgets

Configuration chooses a separately quoted schema/table or a single SELECT.
An ephemeral SCRAM session starts read-only, with a server statement timeout and
a client deadline covering all post-login I/O. A named server cursor and outer
LIMIT fetch at most the effective row cap plus one sentinel. Execution refuses
overflow rather than silently publishing incomplete data; preview returns a
bounded leading sample with honest truncation/count evidence. Enforce cells,
columns and decoded bytes, and check cooperative cancellation between batches.
Close the connection without committing, including after errors and timeouts.
No retry is added here; recovery policy belongs to #137.

Map booleans, signed integers and finite floating-point values to the existing
SDK types. Preserve arbitrary-precision NUMERIC as decimal strings; dates,
times, timestamps and UUIDs are strings. Nullable metadata is conservative,
including empty and all-NULL results. Reject unsupported OIDs and unrepresentable
values with the result column identified. Require unique bounded column names.

Portable definitions may retain only the already-validated
`env:LPS_SECRET_<NAME>` reference, never its resolved value. Narrowly permit that
reference format at the storage boundary; continue rejecting other runtime
references, passwords and machine paths. Resolve secrets afresh on every read.
Use the existing trusted-origin dependency on preview, execute and timer-start
HTTP entry points so hostile websites cannot cause outbound authenticated reads.

## Impact and limits

Plant data is read by the local API and never sent to an external processing
service. Use an operator-provisioned least-privilege SELECT role, trusted CA and
`verify-full` in production. A SELECT parser and read-only transaction are not a
function-permission sandbox: restrict callable database functions and destinations
at deployment. Server/DNS connection establishment retains #135's libpq timeout
limitations. Byte checks occur after bounded driver fetches; a single large field
can allocate before it is rejected. Hard memory/process isolation is separate work.
The client deadline remains in effect even if a SELECT calls `set_config`.

## Verification and human work

Test lexical/AST evasions before any connect call, strict settings, runtime secret
rotation, driver options, row/cell/byte budgets, precision, NULLs, empty results,
unsupported columns, cancellation, closure and fixed redacted failures. Exercise
read, HTTP preview and saved execution against a real SCRAM PostgreSQL instance,
including bad credentials, unreachable port and statement timeout. The existing
CI PostgreSQL service is mandatory when its required-test flag is set.

The owner must personally review/run the change, confirm any individual learning
log in their own words, obtain @adamoug's technical review, and establish whether
Taconics has seen this story. No student testing or customer approval is assumed.

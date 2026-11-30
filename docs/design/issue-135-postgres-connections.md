# PostgreSQL connection configuration and test (#135)

Status: proposed for independent review. Owner: `aboudka2003`; planned
reviewer: `adamoug`. This design precedes implementation on
`feature/135-postgres-connections`, based on main `1be8cf3`.

## Boundary and choice

Add `POST /api/v1/connections/test`. Accept one hostname or IP address, port,
database, user, `secret_ref` and SSL mode. Resolve a password only from the
API process environment, using `env:LPS_SECRET_<NAME>`. The dedicated namespace
prevents requests from selecting unrelated process credentials. A missing or
empty variable fails before any network call. Requests never accept a password,
DSN, connection URL, passfile, SQL or certificate path. No connection metadata
or password is written to SQLite, the workspace or portable definitions.

Choose **psycopg 3 with its binary extra**. It supplies libpq on the supported
Linux, Windows and macOS installations without runtime extension downloads.
Its connection arguments, typed errors and explicit connection lifetime fit
the existing Python API and the later PostgreSQL source (#123). The synchronous
driver runs in FastAPI's worker pool and works with Windows' default event loop.

The alternative is DuckDB's PostgreSQL extension. It offers read-only ATTACH
and efficient bulk scans, but adds extension installation/loading and secret
catalogue/connection-string handling to a simple connection probe. The existing
artifact reader deliberately disables external access and extensions; keep
that boundary intact. Evaluate bulk ingestion separately in #123 rather than
attaching plant databases to the artifact-query connection.

Primary references: [psycopg installation](https://www.psycopg.org/psycopg3/docs/basic/install.html),
[connection lifetime and arguments](https://www.psycopg.org/psycopg3/docs/api/connections.html),
[libpq SSL and timeouts](https://www.postgresql.org/docs/current/libpq-connect.html),
[DuckDB PostgreSQL extension](https://duckdb.org/docs/stable/core_extensions/postgres/overview.html).

## Probe and failure behavior

Use explicit driver keyword arguments, a five-second libpq connection timeout,
read-only session defaults and a two-second statement timeout. Authenticate,
execute only the constant `SELECT 1`, verify its scalar result and close the
connection before returning. Do not pool, persist, retry or execute caller SQL.
At most four probes may run concurrently per API process; excess probes get
429. DNS resolution and a host resolving to multiple addresses can exceed the
libpq timeout; this is not a hard whole-request deadline or process isolation.

Default to `verify-full`; permit `verify-ca`, `require` and an explicit
`disable` for trusted local development. Refuse downgrade modes `allow` and
`prefer`. CA configuration belongs to the operator's libpq environment, never
to the HTTP body. Set GSS encryption off so SSL mode is honored. Pass an
explicit password and null passfile so a missing secret cannot fall back to
`.pgpass`. Explicit connection fields override libpq service defaults; other
libpq environment settings are trusted operator configuration. Use least-privilege database roles;
a read-only session default does not grant or audit role permissions.

Return the existing correlated error envelope, with fixed codes/messages for
authentication, network, timeout, TLS, configuration and unexpected failures.
Connection-establishment errors do not always carry SQLSTATE: use typed errors
and SQLSTATE first, then inspect known libpq diagnostic phrases internally.
Unknown diagnostics remain a generic connection failure. Never return/log
exception text, tracebacks, DSNs, settings, server notices or resolved secrets.
Log only the outcome code and request correlation ID. Responses prohibit caching.
The central logging configuration suppresses psycopg's own raw diagnostic
records, including debug and warning output; API outcome codes remain visible.

Reject untrusted browser origins and cross-site fetches, including before
contacting the database. CLI requests without Origin remain supported. The
deployment stays single-user and loopback-published: this API intentionally
opens an outbound connection to its requested host with the selected dedicated
secret. A trusted local caller can choose that destination. Shared deployment
requires authentication and operator-managed destination authorization first.

## Verification and scope

Unit/API tests cover strict validation, driver arguments, secret rotation and
absence, all failure classes, connection closure, concurrency, origin refusal
and absence of secrets in responses/logs/metadata. A real PostgreSQL CI service
uses synthetic credentials and exercises success, wrong credentials, missing
database and required TLS against a non-TLS server. A required-CI flag makes a
missing service configuration fail rather than silently skip integration.

Update the hash-pinned lock, Wiki architecture/security/tool sources, operator
instructions and Iteration 5 contribution/evidence records. The PostgreSQL
pipeline source, data type mapping, saved connections and builder UI belong to
#123/#136. Independent technical review, merge and stakeholder demonstration
remain separate human acceptance steps. AI assistance: OpenAI Codex drafts
the design, code, tests and documentation and runs the reported checks under
the user's instruction; no independent student work or approval is assumed.

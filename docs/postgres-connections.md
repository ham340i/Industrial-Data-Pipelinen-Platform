# Test a PostgreSQL connection (#135)

`POST /api/v1/connections/test` checks authentication and executes a constant
`SELECT 1` using a temporary read-only session. It closes the connection before
responding. This endpoint does not save a connection or a password, read tables,
register a pipeline block or change the existing SQLite source. PostgreSQL
source execution is #123; the configuration UI is #136.

## Configure the API process

Create a least-privilege PostgreSQL login and arrange its password through your
local secret-management process. Set it in the **API process environment** as
`LPS_SECRET_PLANT_DB` before starting Uvicorn. Restart the API after changing its
startup environment. Never put the value in a pipeline, HTTP request, frontend
`VITE_*` setting, committed file, command-line argument or screenshot. The API
resolves the reference on each test rather than caching a password.

The server must authenticate the login with **SCRAM-SHA-256**, in every SSL mode.
Ask the database administrator to provision a SCRAM password if it uses legacy
MD5 storage. Cleartext password, MD5 and unauthenticated/trust handshakes are
refused before a password response is sent; there is no compatibility fallback.
The PostgreSQL source in #123 must retain this same authentication requirement.

Unset nonempty `PGHOSTADDR` and `PGSERVICE` in the API process. They can supply
a destination address separately from `host`, including through service files;
the test refuses these overrides rather than reporting on a different server.
It does not temporarily change the global environment, so concurrent callers
cannot affect one another's settings. Operator TLS variables such as
`PGSSLROOTCERT` remain supported.

For PowerShell, use a hidden prompt before starting the API:

```powershell
$credential = Get-Credential -UserName "plant_reader"
$env:LPS_SECRET_PLANT_DB = $credential.GetNetworkCredential().Password
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On Bash, a hidden prompt avoids putting the password in shell history:

```bash
read -r -s -p 'PostgreSQL password: ' LPS_SECRET_PLANT_DB
export LPS_SECRET_PLANT_DB
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Compose does not automatically forward host variables. For a containerized API,
use a private Compose override that forwards the selected variable to `api`.
Keep that override outside the repository; do not add a password to `compose.yml`
or `.env.example`. The existing Compose defaults continue to need no credentials.

## Request and response

Send the following JSON through the API explorer at `/docs`, or a trusted local
HTTP client. Use the database host reachable **from the API**, not the browser.

```json
{
  "host": "db.example.org",
  "port": 5432,
  "database": "manufacturing",
  "user": "plant_reader",
  "secret_ref": "env:LPS_SECRET_PLANT_DB",
  "sslmode": "verify-full"
}
```

Host must be one DNS hostname or unscoped IP address; socket paths, URLs, host
lists and connection strings are refused. Port is an integer from 1 to 65535.
Database and user are 1–63 characters of letters, numbers, underscore, period,
dollar or hyphen. The environment name must match `LPS_SECRET_[A-Z][A-Z0-9_]{0,63}`.
Unknown fields, including `password`, `dsn`, `options` and certificate paths,
are refused. The endpoint has no connection-list or secret-list operation.

SSL defaults to `verify-full`: configure a trusted CA with libpq's operator
environment (for example `PGSSLROOTCERT`) and use a matching DNS name. `verify-ca`
and `require` are supported; `require` alone does not promise host identity
verification. `disable` is an explicit opt-in for trusted local development.
Downgrade modes `allow` and `prefer` are refused. GSS encryption is disabled so
the requested SSL policy applies. Active service-file selection and explicit
host-address overrides are refused. Other operator-controlled libpq environment
settings may configure TLS; explicit port, database, user, password, SSL mode,
authentication requirement and limits override their corresponding defaults.

Success returns HTTP 200:

```json
{"status": "ok", "message": "PostgreSQL connection succeeded."}
```

Failures use the existing `error` envelope and `X-Correlation-ID`. Messages and
logs contain no raw driver diagnostics, settings or resolved password. Failures
log the safe exception class, validated SQLSTATE and outcome with the correlation
ID so an unexpected failure can be investigated without exposing its text.

| HTTP | Code | Action |
|---|---|---|
| 422 | `validation_error` | Correct the public settings and remove unknown fields |
| 422 | `postgres_secret_unavailable` | Set the referenced variable in the API environment; values must be 1–4096 characters |
| 422 | `postgres_environment_conflict` | Unset `PGHOSTADDR` and `PGSERVICE` in the API environment |
| 403 | `postgres_origin_denied` | Use the workbench origin or a trusted local CLI |
| 429 | `postgres_busy` | Wait for one of the four active tests to finish |
| 502 | `postgres_auth_failed` | Check the user, secret, SCRAM authentication and PostgreSQL access rules |
| 502 | `postgres_network_error` | Check host, port, DNS and firewall |
| 502 | `postgres_tls_error` | Check SSL mode, server TLS and the trusted CA |
| 502 | `postgres_configuration_error` | Check the database exists |
| 504 | `postgres_timeout` | Check connectivity and server responsiveness |
| 503 | `postgres_connection_error` | Retry and investigate the correlation ID |
| 503 | `postgres_unavailable` | The server refused sessions; wait for capacity or startup and retry |

All POST outcomes prohibit caching. Authentication and database errors are
classified by SQLSTATE where available; connection-time libpq errors may need
known fixed diagnostic phrases after removing quoted identifiers. Words in host,
user or database names do not select an error category. Unknown/localized diagnostics fall back to a generic
connection/network error. Never copy a raw libpq error into an issue or log.

## Limits and trust

The connection timeout is five seconds per libpq attempt. After login, the query
has a two-second server statement timeout and an independent three-second client
deadline. If a server stops responding, the deadline shuts down that session's
socket and the worker returns `postgres_timeout`, releasing its probe slot.
The timer uses a duplicated socket reference and is cancelled/joined before
cleanup, preventing late interruption of a reused descriptor. At most four
probes run per API process. DNS resolution or multiple initial address attempts
can take longer: this is not a hard whole-request wall-clock deadline.
There is no automatic retry or persistent connection
pool. Requests from untrusted browser origins are rejected; this single-user
API remains loopback-published. A trusted local caller intentionally chooses a
network destination and a dedicated secret. Authenticate callers and authorize
destinations before deploying this feature to multiple users or a shared host.

## Real-service integration tests

The backend CI job starts a digest-pinned PostgreSQL 17 service with synthetic
credentials, SCRAM host authentication and TLS disabled. Set these variables
for an equivalent disposable local instance:

```bash
export LPS_TEST_POSTGRES_HOST=127.0.0.1
export LPS_TEST_POSTGRES_PORT=5432
export LPS_REQUIRE_POSTGRES_TESTS=1
```

Create its synthetic database `lps_synthetic` and login `lps_test`, and provide
the synthetic password as `LPS_SECRET_CI_POSTGRES` in the test process. Run
`python -m pytest tests/test_postgres_connection_integration.py -v`. The tests
exercise the actual endpoint, driver and server for success, wrong password,
unknown database and required TLS refusal. The CI flag makes missing service
configuration fail; normal developer runs without a PostgreSQL instance skip
these four integration cases. Never point these tests at a plant database.

The review regressions in `tests/test_postgres_review_regressions.py` also run
without a PostgreSQL installation: real libpq connects to isolated synthetic
protocol peers. They complete SCRAM then go silent, request forbidden auth
methods, or emit FATAL errors with misleading names and server-unavailable
states. They do not substitute for the real-server successful query proof.

See [design and alternatives](design/issue-135-postgres-connections.md) and
[verification evidence](testing/issue-135-postgres-connections.md).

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
the requested SSL policy applies. Operator-controlled libpq environment/service
configuration may supply other client settings; explicit host, port, database,
user, password, SSL mode and limits override their corresponding defaults.

Success returns HTTP 200:

```json
{"status": "ok", "message": "PostgreSQL connection succeeded."}
```

Failures use the existing `error` envelope and `X-Correlation-ID`. Messages and
logs contain no driver diagnostics, settings or resolved password.

| HTTP | Code | Action |
|---|---|---|
| 422 | `validation_error` | Correct the public settings and remove unknown fields |
| 422 | `postgres_secret_unavailable` | Set the referenced variable in the API environment; values must be 1–4096 characters |
| 403 | `postgres_origin_denied` | Use the workbench origin or a trusted local CLI |
| 429 | `postgres_busy` | Wait for one of the four active tests to finish |
| 502 | `postgres_auth_failed` | Check the user, secret and PostgreSQL access rules |
| 502 | `postgres_network_error` | Check host, port, DNS and firewall |
| 502 | `postgres_tls_error` | Check SSL mode, server TLS and the trusted CA |
| 502 | `postgres_configuration_error` | Check the database exists |
| 504 | `postgres_timeout` | Check connectivity and server responsiveness |
| 503 | `postgres_connection_error` | Retry and investigate the correlation ID |

All POST outcomes prohibit caching. Authentication and database errors are
classified by SQLSTATE where available; connection-time libpq errors may need
known diagnostic phrases. Unknown/localized diagnostics fall back to a generic
connection/network error. Never copy a raw libpq error into an issue or log.

## Limits and trust

The connection timeout is five seconds per libpq attempt, the constant query has
a two-second statement timeout, and at most four probes run per API process.
DNS resolution or multiple resolved addresses can take longer: this is not a
hard wall-clock deadline. There is no automatic retry or persistent connection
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

See [design and alternatives](design/issue-135-postgres-connections.md) and
[verification evidence](testing/issue-135-postgres-connections.md).

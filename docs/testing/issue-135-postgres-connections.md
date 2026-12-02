# PostgreSQL connection verification (#135)

## December 1 review follow-up

Starting PR head: `fac8d20`. Mena's six review comments are reproduced and
addressed by this follow-up. Tests use Python 3.12.10 and the repository's
hash-pinned lock, psycopg/psycopg-binary 3.3.9 and bundled libpq 18.0.6.
The declared psycopg minimum is 3.3.9, matching the existing hash-pinned lock and
the bounded-wait adapter contract. No locked version or production CI gate changes.

The focused run passes **108 tests**: the existing 84-case feature/logging run
plus 24 review regressions. This includes real libpq against synthetic protocol
peers; it is not a claim that a local PostgreSQL service or Docker was available.

| Review item | Change | Regression evidence |
|---|---|---|
| 1: session hangs after login | Three-second client deadline bounds the driver’s own waits, closes the session and maps expiry to `postgres_timeout` | Four concurrent peers complete real SCRAM then remain silent; every worker times out and a fifth call is admitted |
| 2: server requests plaintext/MD5 | Explicit `require_auth=scram-sha-256` in every SSL mode | Real libpq rejects cleartext, MD5 and trust peers without sending a password message |
| 3: names select error category | Remove quoted identifiers, match fixed phrases, prefer typed errors/SQLSTATE | Wire FATAL `28P01`/`3D000` cases with `timeout_reader`, `timeout_logs`, `sslmode_audit`; host/user/database name matrix |
| 4: busy/starting server misreported | `postgres_unavailable` with a 503 and server-side recovery message | Actual wire `53300` and `57P03` refusals through the endpoint |
| 5: `PGHOSTADDR` redirects the test | Reject nonempty `PGHOSTADDR` and `PGSERVICE` before secret access/network I/O | API refuses either override without invoking the driver or exposing the variable's value |
| 6: opaque unexpected failures | Log only class, validated SQLSTATE, outcome and correlation ID | Injected unknown driver error logs `BrokenDriver`, `XX000` and correlation ID; private message, host, database and secret remain absent |

The synthetic peers implement only startup/SCRAM/error messages. The existing
real PostgreSQL CI service remains the successful authenticated `SELECT 1`
integration proof. Protocol references:
[PostgreSQL SASL flow](https://www.postgresql.org/docs/18/sasl-authentication.html)
and [message formats](https://www.postgresql.org/docs/18/protocol-message-formats.html).
The API still does not promise a DNS/multi-address whole-request deadline.

Commands: `python -m pytest -q tests/test_postgres_review_regressions.py tests/test_postgres_connections.py tests/test_postgres_connection_api.py tests/test_logging_config.py`;
`python -m mypy`; `python -m ruff check`; `python -m ruff format --check`.
The final local backend suite passed **1,481 tests**, with eight expected skips
(four unavailable PostgreSQL-service cases and four Linux-only benchmark cases),
in 101.70 seconds. Hosted final-revision results are recorded in PR #165.
Strict typing passes all 151 source files and Ruff lint/format pass.
Repository, documentation, release-plan, repository-tool and whitespace checks
are also run. No local Docker or PostgreSQL-service run is claimed.

The first timer implementation (`155b58d`) passed 110 focused cases and the full
local suite (1,483 passed, eight expected skips), plus Linux hosted checks. The
Windows four-slot silent-session regression failed: shutting down a duplicate
socket did not reliably wake libpq. The final adapter passes the remaining
absolute budget to psycopg 3.3.9's own `Connection.wait(timeout=)` and closes on
its internal timeout, with no cancellation round trip. The four-slot test and
four-second assertion are unchanged. Two tests specific to the deleted timer
were removed, leaving 108 focused cases. See the
[locked driver contract](https://github.com/psycopg/psycopg/blob/3.3.9/psycopg/psycopg/connection.py#L479);
revalidate the adapter on driver upgrades.

Local tooling note: an initial mypy cache run failed internally; a fresh-cache
run passed all 151 source files. Python imports also stalled while reading the
Documents checkout. An isolated temporary checkout using the same patch and
hash-pinned lock completed the focused suite in 4.02 seconds (the original
checkout's eventual completed run also passed 110 tests in 21.47 seconds).
These tooling interruptions are not reported as product test failures.

AI contribution: 50% or more AI-generated. Codex authored the follow-up code,
tests and documentation at the user's request. Fresh teammate review and
stakeholder acceptance remain pending.

Date: November 30, 2026. Base main: `1be8cf3`. Branch:
`feature/135-postgres-connections`. Environment: macOS, Python 3.12,
hash-locked dependencies including psycopg/psycopg-binary 3.3.9.

## Scope and current evidence

The implementation provides strict public settings, dedicated environment-secret
resolution, a constant read-only connection probe, correlated static errors,
origin protection and four-probe admission. See the
[design](../design/issue-135-postgres-connections.md) and
[operator guide](../postgres-connections.md).

Initial feature run: **78 passed, four real-service cases skipped** because
this local machine has neither Docker nor PostgreSQL installed. No local
real-server result is claimed. The backend CI job supplies the PostgreSQL
service and sets `LPS_REQUIRE_POSTGRES_TESTS=1`, so these cases must execute.
The full backend run passed **1,272 tests**, with eight skips (four PostgreSQL
service cases and four Linux-only benchmark cases), in 107.29 seconds. After
adding the final raw-driver-log and DNS-rebinding regressions, the affected
feature/logging run passed **84 tests** (80 new feature cases plus four existing
logging tests). Strict mypy passes all 137 source files; Ruff lint and formatting,
repository hygiene, 220-document link checks, release-plan validation, all 45
repository-tool tests and whitespace checks pass. Hosted CI on the final
revision will verify the complete suite with the PostgreSQL service.

## Commands

```bash
python -m pip install --only-binary :all: --require-hashes -r requirements.lock
python -m pytest tests/test_postgres_connections.py tests/test_postgres_connection_api.py tests/test_postgres_connection_integration.py -q
python -m ruff check
python -m ruff format --check
python -m mypy
python -m pytest -q
python3 scripts/check_repository.py
python3 scripts/check_docs.py
python3 scripts/check_release_plan.py
python3 -m unittest discover -s scripts/tests -q
git diff --check
```

## Cases and limits

- Schema: DNS/IP, strict port, bounded identifiers, required secret namespace,
  SSL modes, rejection of passwords/DSNs/options/paths and unknown fields.
- Secret lifecycle: absence, empty/oversized values, fresh resolution after
  rotation, masked representation, explicit driver arguments and null passfile.
- Driver lifecycle: constant query, normal and exceptional context exit,
  unexpected results, all outcome classes and capacity recovery after errors.
- Security/API: no secret or raw exception in public responses, logs or local
  metadata; no exception traceback; correlation IDs; cache prohibition; hostile
  Origin and cross-site fetch rejection; OpenAPI contains no password field.
  Raw psycopg debug and warning records are also filtered by central logging.
- Concurrency: four held worker probes are admitted and a fifth is refused.
- CI integration: actual server success, wrong password, missing database and
  required TLS refusal against the deliberately non-TLS synthetic service.

No plant data, customer credentials, stakeholder demonstration, performance
claim or independent human review is included. The libpq connection timeout
does not bound DNS or all multi-address attempts. Startup read-only settings
are defense in depth, not a substitute for a least-privilege database role.

## Failed experiments and corrections

An explicit empty libpq `service` parameter was tried to suppress inherited
service selection. A direct libpq probe showed it instead requests a service
with an empty name and fails. The parameter was removed before publication;
explicit connection settings override corresponding service defaults and
other libpq environment settings are documented as trusted operator inputs.

OpenAI Codex authored and executed this verification under the user's direction.
Independent technical review by `adamoug`, stakeholder status and merge remain
pending until recorded on the pull request.

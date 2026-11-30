# PostgreSQL connection verification (#135)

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

# Verification: PostgreSQL source (#123)

Date: December 7, 2026. AI contribution: 50% or more AI-generated.
OpenAI Codex implemented and ran the recorded checks at aboudka2003's request.
Independent student testing, teammate review and stakeholder sign-off are pending.

## Local environment and results

Isolated checkout from current main; Python 3.12.10 on macOS. Installed the
unchanged existing hash-pinned backend lock plus SQLGlot 29.0.1 (MIT); its wheel
and source hashes are included in the lock. Unrelated locked versions were kept.
Coverage tooling is local verification tooling only, not an application dependency.

- `python -m pytest tests/test_postgres_source.py --cov=app.sources.postgres --cov=app.sources.postgres_query --cov=app.sources.postgres_types --cov=app.blocks.postgres --cov-report=term-missing -q`: 89 passed; 99% aggregate statement coverage (225 statements, three uncovered), repeated after the maintainability cleanup.
- Full local backend suite: `python -m pytest -q` — 1,659 passed, 24 skipped, 140 warnings in 120.46 seconds. Skips: 18 real PostgreSQL cases (four existing connection cases plus 14 source cases) and six Linux-only memory benchmarks. The warnings include the existing FastAPI/Starlette TestClient deprecation. Latest full-suite/hosted rerun outcomes are reported in PR #172.
- `python -m ruff check`, `python -m ruff format --check`, `python -m mypy`: passed (161 Python files checked).
- Mutation check: temporarily changed integer conversion to add one. The mapping cases failed twice (nine passed); restored the implementation and all 89 source cases passed. The mutation was never committed.
- Repository configuration, release-plan and Markdown checks passed; repository tooling unit tests: 45 passed.

Git index/pack and Python reads in the generated Documents checkout later timed
out. Verification was moved to an isolated `/private/tmp` checkout, preserving
the same base commit and intended changes. The final commands above and source
coverage were repeated successfully there; logs stay outside the repository.

The source cases cover pre-connect SQL refusal (including modifying CTEs,
comments and dollar quotes), regenerated SELECT stability, strict settings,
identifier quoting, secret rotation/SCRAM options, row/cell/byte budgets,
bounded sentinel reads, empty metadata, exact NUMERIC conversion, nullable
values, unsupported OIDs and values with the column identified, cancellation,
admission capacity, connection closure, hostile browser origins and private
diagnostic suppression. Driver doubles are used only at the I/O boundary.

## Real PostgreSQL and hosted checks

Fourteen additional real-service cases cover table reads, SELECT syntax,
NULL/empty metadata, numeric precision, cell-limited preview, row overflow,
unsupported empty columns, server timeout, wrong credentials, unreachable port,
HTTP preview → saved execution → Parquet artifact query, failure with no partial
artifact, actionable preview errors and a writing function refused by read-only
transaction mode. The existing CI PostgreSQL service is used; missing service
configuration fails when `LPS_REQUIRE_POSTGRES_TESTS=1`.

The initial hosted PostgreSQL run on `2bd884d` had 1,681 passing tests, one
failure and one platform skip. The failure was the HTTP integration fixture:
it requested a two-cell budget for a six-column upstream source. The reader
correctly refused it. Corrected the test budget to six cells, preserving the
same one-row/two-column selected output, and documented that budgets apply at
every upstream node. No production budget was relaxed. Final hosted outcomes
are reported in PR #172's checks.

Hosted backend verification then passed 1,682 tests with one platform skip on
`ebda87b`, including all 14 PostgreSQL source cases. SonarCloud's passing gate
also reported reader complexity and test assertion/setup smells. Split result
collection, row conversion and overflow policy into small helpers; moved test
setup outside expected-exception scopes and separated composite assertions.
The same 89 source cases and 99% coverage passed after this cleanup; final
hosted checks verify its new head without relaxing the budgets.

Local PostgreSQL 16.2 initialization was attempted with default and mmap memory
settings. Both were denied by the execution sandbox at `shmget` (Operation not
permitted). No real database success is inferred from the local mocked tests.
The local database integration cases are skipped; hosted PostgreSQL CI remains
required and its results are reported in the linked pull request's checks.
Docker is unavailable locally; existing Compose/standalone CI jobs
must validate container installation of the updated lock.

## Remaining acceptance

Personal student review/run, independent technical review, customer sign-off and
merge are not supplied by automated checks. The user does not know whether
Taconics has seen this story; keep sign-off pending and ask at the next meeting.
The repository does not link a configured Project board, so In Progress status
cannot be confirmed. The dedicated frontend configuration flow belongs to #136.

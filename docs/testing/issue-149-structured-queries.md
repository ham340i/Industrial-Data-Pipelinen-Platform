# Issue #149 verification: structured output queries

Issue: [#149](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/149). Branch: `feature/149-structured-output-queries`, based on main at `ef5fa06`. Design: [ADR-0008](../architecture/decisions/ADR-0008-structured-output-queries.md).

## Acceptance criteria

| Criterion | Evidence |
|---|---|
| Pydantic query model: columns, filters, sort, group-by, aggregates | `StructuredQuery` in `app/artifacts/structured.py`; shape tests in `tests/test_structured_query.py` |
| Every column, operator and value validated against the artifact schema | `check_query`; tests for unknown and repeated names in every list, wrong value types per column type, 64-bit integer bounds, float precision, boolean operators, null-check values, and `sum`/`mean` on non-numeric columns |
| Invalid queries return an error naming the field | HTTP 422 `invalid_query` with `field`, e.g. `filters[0].value`; unit and API tests assert the exact path for each case |
| Design note: the server builds SQL from validated parts, with no raw SQL from the client | ADR-0008; a test asserts the model has no SQL-like field; unknown keys such as `sql` are refused |

## Failure cases

Unknown fields, including SQL text, are refused at their parent path without repeating the key. Non-object bodies and invalid JSON are refused. A submitted value never appears in the response or the log. Missing artifacts return 404. CSV artifacts and artifacts without a schema are refused. The response size limit is checked exactly at its edge, including the look-ahead row. Existing error responses keep their recorded shape: `field` appears only when it is set, which the existing contract test confirms.

## Observed results

Local machine: macOS, Python 3.12, December 2, 2026.

| Command | Result |
|---|---|
| `python -m pytest -q` | 1448 passed, 4 skipped (71 new) |
| `python -m pytest -q tests/test_structured_query.py tests/test_structured_query_api.py` | 71 passed |
| `python -m ruff check`, `python -m ruff format --check`, `python -m mypy` | Clean |
| `check_repository.py`, `check_docs.py` | Passed |

**Injected faults.** 13 deliberate bugs were introduced into `structured.py` one at a time, for example removing the 64-bit bound, allowing `gt` on booleans, dropping the look-ahead row from the cell limit and echoing unknown keys. The first run caught 11. The two that survived showed real test gaps: no test sat exactly on the cell-limit edge, and no unknown key matched a real field name. Two tests were added, and all 13 are now caught.

**Not verified here.** Executing a checked query against DuckDB is #128. CI results will be linked on the pull request.

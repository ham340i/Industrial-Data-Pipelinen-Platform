# Governed artifacts and bounded queries

Issue [#28](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/28)
links successful CSV and Parquet sink publications to their producing run and
immutable pipeline revision. The implementation is local-first: metadata is in
SQLite and artifact bytes remain beneath the configured workspace root.

## Configuration

`LPS_WORKSPACE_ROOT` selects the private local workspace. Its default is
`local-data/workspace`. Immediate and timer execution publish sink files under
`<root>/<project id>/<resource_ref>`, and artifact queries resolve the stored
logical resource reference inside that same project folder (aligned by the
issue #37 integration matrix; previously the query looked beneath the bare
root and reported every executed artifact as unavailable). API
clients never submit or receive a resolved machine path.

## Metadata endpoint

`GET /api/v1/artifacts/{artifact_id}` returns the artifact ID, logical
`resource_ref`, format, row count, declared schema, producing run, pipeline and
pipeline revision, node and publication time. Migrated legacy records remain
readable with `data_schema: null`; they are not queryable until a real schema is
available.

## Query endpoint

`POST /api/v1/artifacts/{artifact_id}/query` accepts only this shape:

```json
{"columns":["name","value"],"offset":0,"limit":100}
```

`columns` is an optional projection from the registered schema. An empty list
selects all registered columns when there are at most 100. Limits are 500 rows,
100 columns, 50,100 fetched cells including the one-row pagination look-ahead,
and offset 1,000,000. The response contains column names, row arrays,
provenance IDs and `has_more`.

There is no SQL field and no path field. Only a registered Parquet artifact ID
can reach DuckDB. CSV metadata is discoverable but CSV queries are rejected.
Unknown columns, missing files, unsafe stored references and unsupported result
values produce stable error envelopes without disclosing local paths.

## Structured query check (#149)

`POST /api/v1/artifacts/{artifact_id}/structured-query/validate` checks a
structured query against the registered schema without reading the file.

```json
{
  "filters": [{"column": "value", "operator": "gt", "value": 10}],
  "group_by": ["name"],
  "aggregates": [{"column": "value", "function": "sum", "output_name": "total"}],
  "sort": [{"column": "total", "direction": "desc"}],
  "limit": 50
}
```

Operators are `eq`, `ne`, `lt`, `le`, `gt`, `ge`, `is_null` and `is_not_null`.
Functions are `count`, `sum`, `mean`, `min` and `max`. A valid query returns its
output columns and types. A refused one returns HTTP 422 with code
`invalid_query` and a `field` such as `filters[0].value`. The rules are in
[ADR-0008](architecture/decisions/ADR-0008-structured-output-queries.md).

## Execute a structured query (#128)

Send the same JSON to `POST /api/v1/artifacts/{artifact_id}/structured-query`.
The response includes the artifact, run and pipeline revision IDs, typed
`columns`, `rows`, `offset`, `limit` and `has_more`. Increase the offset by
the returned limit to request the next page of the same query.

Without a sort, individual rows follow the Parquet file's row order and
grouped rows sort by their group keys. Ties use the file row position or
the remaining group keys. Nulls sort last. Filtering, grouping and ordering
happen before pagination. `count` counts non-null values, and `sum`, `mean`,
`min` and `max` return null for a group with no non-null values.

Execution uses a read-only DuckDB connection scoped to the registered file,
the existing 64 MB memory limit and one DuckDB thread. The five-second deadline
covers execution and fetching. A timeout returns HTTP 503 with code
`query_timeout`.

In a local Windows API test with generated Parquet files, a filtered page,
a sort at 20% of the file, and a grouped mean and count all completed under
the deadline. The highest p95 across the three queries was 0.072 seconds at
50,000 rows and 0.207 seconds at 500,000 rows, with one initial request and
20 measured repeats per query. At two million rows and 200,000 groups, the
slowest request was 0.563 seconds across one initial request and three repeats
per query. These measurements support keeping the five-second deadline for now.

## Example

```powershell
$body = @{ columns = @("name"); limit = 25 } | ConvertTo-Json
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/api/v1/artifacts/ARTIFACT_UUID/query `
  -ContentType application/json -Body $body
```

See the [design](architecture/artifact-governance.md) and
[verification record](testing/issue-28-artifact-query.md).

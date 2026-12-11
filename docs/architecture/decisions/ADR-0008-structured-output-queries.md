# ADR-0008: Structured output queries

- Status: Proposed, pending review by karimikhaeil
- Date: 2026-12-02
- Related issues: [#149](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/149), then [#128](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/128) (runs the query) and [#150](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/150) (query builder UI)

## Context

The Release 1 artifact query (#28) returns a page of selected columns. Release 2 feature F8 lets an analyst filter, sort, group and aggregate a Parquet output without writing SQL. The query reaches DuckDB, so anything the client sends must not be able to change the SQL statement. This decision covers the request format and its checks. Nothing in #149 reads data.

## Decision

**The client sends parts, never SQL.** A query is a JSON object with `columns`, `filters` (column, operator, value), `group_by`, `aggregates` (column, function, output name), `sort` (column, direction), `offset` and `limit`. There is no field that holds SQL or an expression, and unknown fields are refused. The server builds the statement in #128: column names are quoted identifiers that were checked against the artifact schema, operators and functions come from fixed lists, and values are bound parameters.

**Two layers of checks.**
1. Pydantic checks the shape and bounds: types, fixed lists of operators (`eq`, `ne`, `lt`, `le`, `gt`, `ge`, `is_null`, `is_not_null`), functions (`count`, `sum`, `mean`, `min`, `max`) and directions, lengths, and list sizes.
2. `check_query` checks everything that depends on another field or on the artifact. Every name must be in the schema, and names cannot repeat. A filter value must match its column's type. The rules follow the Filter block, so a query and a pipeline agree: integers must fit in 64 bits, number columns accept finite numbers and only those integers that a 64-bit float holds exactly, and boolean columns allow only `eq` and `ne`. Null checks take no value, and comparisons require one. `sum` and `mean` need a numeric column. The response size limit from #28 also applies.

**Grouped queries.** When `group_by` or `aggregates` is present, the result is the group-by columns followed by the aggregates, so `columns` must be empty. A grouped query sorts only by those output names. Aggregate result types match the Aggregate block: `count` is an integer, `mean` is a number, and the other functions keep the column's type. An aggregate without `group_by` summarizes the whole table, and `group_by` without aggregates returns distinct groups.

**Errors name the field.** A refusal is HTTP 422 with code `invalid_query` and a `field` path such as `filters[0].value`, so #150 can show the message next to the input. The path is built only from model field names and list positions. An unknown key is reported at its parent, because the key itself is user input. Messages are fixed text and never repeat a submitted value. The `field` key appears only on errors that set it, so every existing error response keeps its recorded shape.

**Endpoint.** `POST /api/v1/artifacts/{artifact_id}/structured-query/validate` checks a query against the registered schema and returns the output columns and their types. It reads metadata only, so it works before #128 exists and lets the UI check a query without running it.

## Alternatives

- **Let the client send a SQL `WHERE` clause and check it with a parser.** It is flexible, but the security of the whole feature would then depend on the parser recognizing every dangerous construct. DuckDB is also locked down (#32), but that is a second layer, not the main control.
- **Reuse the pipeline expression language (ADR-0006).** It already has a safe parser, but its grammar is larger than a query builder needs, and errors would point to a position in an expression rather than to a form field.
- **Let Pydantic validators check against the schema.** A model validator cannot see the artifact, and its errors have no field path for cross-field rules. One explicit function gives every refusal an exact path.
- **Apply `columns` to grouped queries too.** This would require rules for selecting an aggregate before it is defined. Leaving `columns` empty keeps one meaning per field.

## Consequences

- #128 receives a `CheckedQuery` whose names are known to exist and whose values have the right Python type. It still owns SQL generation, parameter binding, paging and the DuckDB limits from #28.
- The error envelope gains an optional `field`. The frontend error parser already accepts it.
- The limits of 20 filters, 20 group-by columns, 20 aggregates and 10 sort keys are guesses. They keep requests small and can be raised later without breaking clients.

## Risks

- **Drift from the Filter and Aggregate blocks.** If the blocks change their type rules, queries could start disagreeing with pipelines. Tests pin the shared cases, but nothing enforces that the two stay the same.
- **String comparison order** for `lt` and `gt` is decided by DuckDB in #128 and is not specified here.

## Execution and paging (#128)

Execute the checked query directly over the registered Parquet file. Reuse
the artifact query's file-scoped DuckDB connection and resource settings.
Quote column names, select operations from fixed maps and bind filter values,
the registered file path, and pagination parameters.

Use the existing offset and limit contract with a one-row look-ahead. A simple
query adds the Parquet row position as the final sort key. Grouped queries add
the remaining group columns, in the requested grouping order. Applying these
keys before the limit makes adjacent pages repeatable on the same artifact.

Keep the synchronous endpoint and interrupt DuckDB after five seconds. Cursor
pagination would change the client contract and would still require computing
groups. A background queue would add job state and polling. Revisit the
deadline if representative workloads run close to it routinely.

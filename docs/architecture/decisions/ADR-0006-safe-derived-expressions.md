# ADR-0006: Safe derived-column expressions

- Status: Accepted
- Issues: #138, #124
- Date: 2026-11-25

## Context

Process specialists need to calculate a new column from existing table values.
Expressions must be checked before execution and must not execute Python code.
The table contract currently supports string, integer, number, and boolean
columns; it does not define a date type.

## Decision

Implement a small expression language parsed into a syntax tree and compiled
directly to Polars expressions. Never use `eval`, `exec`, or Python compilation
to evaluate user input.

Column references use `col("column name")`, allowing names that are not valid
Python identifiers. The initial grammar supports:

- String, finite numeric, boolean, and null literals.
- Parentheses and unary `+`, `-`, and `not`.
- Arithmetic `+`, `-`, `*`, `/`, and `%`.
- Comparisons `==`, `!=`, `<`, `<=`, `>`, and `>=`.
- Boolean `and` and `or`.
- Positional calls to an explicit whitelist of functions.

The initial function whitelist is:

- String: `concat`, `contains`, `ends_with`, `length`, `lower`, `replace`,
  `starts_with`, `trim`, `upper`.
- Math: `abs`, `ceil`, `floor`, `log`, `round`, `sqrt`.
- Null handling: `coalesce`, `is_null`, `is_not_null`.
- Dates: `date_diff`, `day`, `month`, `year`.

Date functions accept ISO `YYYY-MM-DD` strings and return integer results.
They do not add date or datetime types to the table contract. `date_diff(a, b)`
returns the number of days from `b` to `a`.

The compiler infers one of the existing SDK scalar types and nullability.
Arithmetic requires numeric operands, except string concatenation with `+`.
Mixed integer/number arithmetic produces a number. Comparisons require compatible
types; boolean values support equality comparisons only. Null comparisons use
`is_null()` or `is_not_null()`. Type and syntax errors include a 1-based
character position in the expression.

The safe grammar, allowed functions, function arities, input length, syntax-tree
node count, and nesting depth are checked while the expression is edited. The
compiler additionally rejects unknown columns and type mismatches against the
actual input schema before execution or preview. Errors identify a 1-based
character position.

A derived-column transform appends a new name or replaces an existing column
in place. Its output schema records the inferred type and nullability. Runtime
evaluation is frame-native and preview processes only the bounded input sample.
Integer overflow, division by zero/non-finite results and invalid date casts fail
with a structured error; they are not silently converted to null. Null input
values continue to propagate according to the expression's inferred nullability.

## Alternatives considered

- **Python `eval` or `exec`:** rejected because expressions would execute
  arbitrary Python rather than a bounded calculation language.
- **String rewriting into Polars code:** rejected because substitutions are
  difficult to validate reliably and can introduce unintended syntax.
- **Adding date types to the table contract:** deferred because it changes the
  shared schema, serialization, and source/sink contracts beyond this issue.
- **A third-party expression parser:** deferred to avoid adding a dependency for
  the intentionally small initial grammar.
- **Converting invalid results to null:** rejected for this block because it
  could conceal bad process measurements; execution errors remain explicit.

## Consequences

The language is deliberately smaller than Python and documents its operators,
functions, type rules, and date-string format. Adding a function or syntax form
requires updating the compiler, type-checking tests, and this decision record.

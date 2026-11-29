# Quality rule authoring (#142)

The rule editor uses the saved array of discriminated rules from #125 and
the accessible configuration layout from #130. Each visible input writes
to the graph draft so the existing pipeline validator checks the values
that would actually run. When a draft value is incomplete, it remains
visible and the form explains what to fix. The backend remains authoritative
for the Polars regular-expression dialect.

Validation paths returned by the server identify a rule position and field.
The editor maps the Pydantic discriminator segment to the visible field
before displaying the message or focusing the control. Common fields
survive a rule type change. Fields specific to the old type are dropped.

The library exposes Quality Rules. The preview endpoint accepts
`quality.rules@1.0.0` as the selected terminal node. The existing preview
planner admits its upstream nodes under the same capability rules used for
other previews. If an upstream node cannot be sampled, the builder displays
the existing diagnostic for that node.

Preview evaluates the bounded input with the same predicates as execution.
The planner retains its request, row, cell, read and time limits. Rule
evaluation also caps the number of row-rule evaluations at the cell budget.
The optional `quality_rules` response field gives each rule's name, column,
failure policy and zero-based failing positions in the returned sample.
Rule names and column labels in these results use the existing redactor.
The builder numbers sample rows from one and uses the same numbering for
the failing positions. For uniqueness, the result describes repeats within
the returned sample.

Preview reads through the existing project-scoped resource resolver and
uses the preview methods of the admitted blocks. It creates no run or
revision, writes no output, and keeps the sample results in the response.

A single JSON textarea would preserve the transport shape but obscure the
relationship between a rule type and its fields. A separate draft store
would duplicate the graph state and could let execution use older values.

## Verification

The component tests exercise all five rule types, fractional bounds, leap
days, nested validation paths, and preserved unsupported configurations.
The API tests cover position ordering, row and evaluation limits, redaction,
invalid rules, unavailable preview paths and the absence of run or output
side effects. The standalone browser test authors a rule, rejects an invalid
bound, previews rows 2 and 3, confirms no run or output was created, then
saves and executes the rule and verifies the persisted report.

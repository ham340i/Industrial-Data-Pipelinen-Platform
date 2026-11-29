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

This local slice exercises the rule editor for saved quality nodes. The
remaining bounded preview needs to evaluate a sample with the same predicates
without recording a run. The final builder workflow should expose the block in
the library with the preview and report verified together.

A single JSON textarea would preserve the transport shape but obscure the
relationship between a rule type and its fields. A separate draft store
would duplicate the graph state and could let execution use older values.

## Verification

The component tests exercise all five rule types, fractional bounds, leap
days, nested validation paths, and preserved unsupported configurations.
The standalone browser test opens a saved rules block, rejects an invalid
bound, saves the corrected rule and shows its warning in the run report.

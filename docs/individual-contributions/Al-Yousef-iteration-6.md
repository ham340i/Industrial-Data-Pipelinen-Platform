# Al-Yousef · Iteration 6

## Column quality rules

I worked on the design, implementation and testing of [#125](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/125).
An analyst can now check a column against a numeric or date range, a pattern,
a set of allowed values or a uniqueness rule. Each rule can warn the analyst
or stop the pipeline. [PR #158](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/158) merged into `main` on November 29.

The main design question was how to explain a failure when the pipeline stops
before it writes a file. I used one [quality block](../../app/blocks/quality_rules.py)
to evaluate all the rules on the same input. A separate block per rule could
stop the pipeline before the analyst saw the other failures. The block returns
the original input when the run can continue.

The [run recorder](../../app/runs/recorder.py) saves each rule's counts and up to
20 zero-based row positions in SQLite alongside the final run state. That keeps
the evidence available after a failed run without copying the values from
those rows. The [design note](../architecture/column-quality-rules.md) covers
the alternatives. The run report and builder controls belong to
[#141](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/141) and [#142](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/142).

## What I tested

I tested the rule checks and the difference between warning and stopping a run.
The [API test](../../tests/test_quality_rules_api.py) uses the same four rows
in both modes. Two rows fail the range check at positions 1 and 3. With
`warn`, the CSV is written. With `fail`, the export is skipped. Both runs
keep the same failure counts and positions.

The [rule tests](../../tests/test_quality_rules.py) cover empty inputs,
inclusive bounds, invalid dates, nulls and duplicates. One case has 25 failures.
The count stays at 25 while the stored sample stops at 20. An invalid regular
expression or inverted range is rejected before a run starts.

- [Implementation commit](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/commit/d2bd8f7bd0278e227652ac8062c0cf13e80bb84e) and [original CI run](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/actions/runs/46219044016).
- On December 15, Codex reran `python -m pytest -q tests/test_quality_rules.py tests/test_quality_rules_api.py -p no:cacheprovider --tb=short`
  on Windows with Python 3.12 and the locked dependencies at [`b9ed1ce`](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/commit/b9ed1ce3033e100f4258cb3da64fb6fd114ad17a).
  All 23 tests passed outside the sandbox. The first sandboxed run had 22 passes
  and one CSV write failure in the warning case. No code changed between runs.

## Review and follow-up

- My [review of #175](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/175#pullrequestreview-6363594463)
  flagged a case where integer remainder by zero could turn into a plausible
  fallback value. I also asked for a test that edits an invalid expression and
  checks that the error clears. This was a comment on the draft.
- On #158, `menaboulus` approved before merge in place of the planned reviewer,
  `MarcElHaddad1`. The approval contains no written technical feedback.
- [Stakeholder confirmation requested](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/125#issuecomment-7756387045).
  The decision is still pending.

## AI assistance

**AI contribution: 50% or more AI-generated**

I directed the work and contributed to the design, implementation and testing
of #125. OpenAI Codex generated the initial design, code, tests and documentation
and ran the recorded automated checks. Codex also ran the review probes on #175
and drafted the review, signoff request and this update.
The [original disclosure](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/158#ai-assistance) lists the assisted files.

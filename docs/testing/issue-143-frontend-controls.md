# Frontend control refactoring verification (#143)

Recorded November 30, 2026. Starting checkout: b51bd93. This is local verification, not a
claim of CI, independent review, stakeholder acceptance or merge.

## Scope and design

See the [design](../design/issue-143-frontend-controls.md). RunControls,
PipelineControls, WorkspaceSettings, RunMonitor, Projects, PreviewPanel and Canvas
now compose focused views and domain hooks. Existing API clients, error types,
polling intervals, execution-generation checks, preview session keys, cancellation,
focus restoration and labels are retained. No backend contract or data migration
changed. The reviewed PR #119 workspace initialization distinction was integrated
because it was absent from the starting checkout.

Two regression cases were added: input entered before workspace discovery survives
the first settings response; the builder restores the workspace's saved project
when settings arrive. Existing component/browser assertions were retained.

## Complexity and function length

Measured with the installed ESLint rules, counting nonblank, noncomment lines.
Inline callbacks are checked independently. Scoped enforcement is now part of
`npm run lint` and therefore `npm run check` and existing CI frontend jobs.

| Function | Before complexity | After complexity | After lines |
|---|---|---|---|
| RunControls | 40 | 1 | 11 |
| PipelineControls | 25 | 1 | 15 |
| perform (pipeline operation) | 16 | 8 | 34 |
| WorkspaceSettings | 24 | 2 | 17 |
| RunMonitor | 20 | 2 | 40 |
| Projects | 17 | 2 | 23 |
| Session, now PreviewSession | 17 | 5 | 44 |
| BlockCard | 16 | 12 | 44 |

All functions in the seven source files and extracted `state/use*.ts`, `canvas/`
and `preview/` modules are at most complexity 12 and 47 measured lines. No new
exceptions or rule suppressions were needed. The audit also checked the longer
GraphCanvas and preview Results/Controls/PreviewPanel siblings. The ignored local
`outputs/issue-143/complexity.json` contains per-function measurements. Unrelated
App, validation and configuration-form exceptions remain documented separately.

## Environment

- Windows; Node.js 24.22.3 and bundled npm 11.19.1, downloaded from the official
  Node distribution and verified against its SHA-256 manifest into ignored
  `outputs/tooling/`. The system Node.js 22.12.0 could not initialize the test
  workers because the installed undici dependencies require newer runtime APIs.
- Real API browser tests used an isolated Python 3.13.1 environment under
  `outputs/tooling/api-env`, installed with `--only-binary :all: --require-hashes`
  from the unchanged `requirements.lock`. Python 3.12/remote CI remain unverified.
- Playwright used the installed Microsoft Edge executable via
  `PLAYWRIGHT_CHROME_PATH`. No browser assertions were changed.
- Browser metadata, input and output files were synthetic and isolated under
  `frontend/test-results/issue-143/`; no user workspace was used.

## Commands and results

Commands below run from `frontend/` unless stated otherwise, with the local
Node.js 24 directory first on PATH.

| Check | Result |
|---|---|
| `npm run check` | Passed: ESLint (including both new limits), Prettier, strict TypeScript, 25 Vitest files / 238 tests, production build |
| `npm run test:browser` | 4 passed; exit 0 after test-server cleanup described below |
| `npm run test:standalone` | 16 passed against the real API/Vite server; exit 0 after test-server cleanup |
| `LPS_STANDALONE_MODE=preview npm run test:standalone` | 16 passed against the real API/production-preview server; exit 0 |
| `npm run test:release` | 2 passed: full author/preview/validate/execute/output/reopen/recovery workflow and SQL workflow; exit 0 |
| Repository-root `python scripts/check_repository.py` | Passed |
| Repository-root `python scripts/check_docs.py` | Passed: 216 Markdown files, local links/anchors and whitespace |
| `git diff --check` | Passed |
| Compose browser smoke | Not run: Docker client is installed, but the Docker engine pipe/daemon is unavailable |

The first shell and standalone runs completed their tests but hung during Windows
test-server teardown because Playwright's taskkill-based process-tree cleanup was
restricted in the sandbox. Only the identified Vite/Uvicorn test servers were
stopped; both runners then reported passing summaries and exit 0. The later
production-preview and release suites ran with process cleanup permitted and
terminated normally. Ignored local logs are in
`outputs/issue-143/standalone-preview.log` and `release.log`; the release reporter
also wrote HTML and JUnit results under `frontend/playwright-report/release/` and
`frontend/test-results/release.xml`.

An initial extraction check caught a punctuation-encoding change in execution
status text; it was corrected before the full passing check. The initial Node 22
worker failure and the Windows teardown limitation were environment failures, not
claimed passing runs.

## Post-merge CI suppression repair

Job [141662317612](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/actions/runs/46363040824/job/141662317612)
failed at merged revision `7310283`. The merge brought in frontend-wide lint
enforcement and an ESLint suppression baseline containing the old control
violations. Lint rejected the unused suppressions before Vitest could produce
its JUnit artifact. The local branch was fast-forwarded to that failing revision.

Ran `eslint . --prune-suppressions --max-warnings 0`, then formatted the resulting
JSON with Prettier to restore its required final newline. This removed 19 unused
violation suppressions across the seven refactored controls, retaining nine
still-used function-length suppressions elsewhere. Rules and CI artifact checks
were not relaxed.

Verification: `CI=true npm run check` passed lint, formatting, strict TypeScript,
all 238 tests in 25 files, and the production build. Confirmed a freshly generated
`frontend/test-results/vitest.xml` containing 238 tests, zero failures and zero
errors. The log is in ignored `outputs/issue-143/ci-suppression-check.log`.
Codex performed the pruning and local verification; a new remote CI run remains
pending.

## December 1 merge declaration repair

The preceding passing results describe earlier revisions. After merge commit
`7e5d317`, [PR #164](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/164)
failed lint and TypeScript checks because both merge parents supplied the same
workspace declarations. Removed the duplicate `useEditorStore` import and
`workspaceKey` declaration in `ProjectWorkspace.tsx`, and the duplicate
`workspaceEpoch` property in `state/editor.ts`. The remaining workspace subscription,
effect dependency and epoch increment retain the intended behavior.

Verified locally with Node.js 24.22.3: `CI=true npm run check` passed lint,
formatting, strict TypeScript, all 239 tests in 25 files, and the production build.
The freshly generated `frontend/test-results/vitest.xml` reports 239 tests with
zero failures and zero errors. The ignored log is
`outputs/issue-143/merge-duplicate-check.log`. Repository checks, documentation
checks and `git diff --check` also passed.

The original failing CI run also reported missing test artifacts because lint or
compilation stopped before tests ran. SonarCloud identified the duplicate
`workspaceEpoch` property as the reliability issue failing its quality gate.
Browser, Docker and remote SonarCloud checks have not been rerun locally for this
repair; the new remote CI results remain pending.

## Remaining delivery gates

Compose browser coverage requires a running Docker daemon. Independent technical
review by the planned reviewer, remote CI, stakeholder status and merge remain
pending. No issue status was changed.

AI contribution: 50% or more AI-generated. OpenAI Codex generated the refactor,
regression cases and documentation and executed these checks after user approval.

// AI contribution: 50% or more AI-generated
import js from "@eslint/js";
import tseslint from "typescript-eslint";
import hooks from "eslint-plugin-react-hooks";
import globals from "globals";

export default tseslint.config(
  { ignores: ["dist", "coverage", "test-results", "playwright-report"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
    plugins: { "react-hooks": hooks },
    rules: hooks.configs.recommended.rules,
  },
  {
    // Issue #143: enforce the refactored controls and their extracted modules.
    files: [
      "src/{RunControls,PipelineControls,WorkspaceSettings,RunMonitor,Projects,PreviewPanel,Canvas}.tsx",
      "src/state/{useRunExecution,usePipelineControls,useWorkspaceSettings,useRunHistory,useProjects}.ts",
      "src/{canvas,preview}/**/*.{ts,tsx}",
    ],
    rules: {
      complexity: ["error", 15],
      "max-lines-per-function": [
        "error",
        { max: 50, skipBlankLines: true, skipComments: true },
      ],
    },
  },
);

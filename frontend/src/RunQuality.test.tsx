// AI contribution: 50% or more AI-generated
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";
import { RunQuality } from "./RunQuality";
import { parseRunQuality, type QualityRuleResult } from "./api/runQuality";
import { type RunDetail } from "./api/runs";
import { server } from "./test/server";

const project = "11111111-1111-4111-8111-111111111111";
const pipeline = "22222222-2222-4222-8222-222222222222";
const runId = "33333333-3333-4333-8333-333333333333";
const endpoint = `http://127.0.0.1:8000/api/v1/runs/${runId}/quality`;

const detail: RunDetail = {
  schema_version: 1,
  id: runId,
  project_id: project,
  pipeline_id: pipeline,
  pipeline_revision_id: pipeline,
  revision: 1,
  state: "succeeded",
  created_at: "2026-11-28T00:00:00Z",
  started_at: null,
  ended_at: null,
  duration_ms: null,
  row_count: 4,
  error: null,
  blocks: [
    {
      position: 1,
      node_id: "gate",
      block_id: "quality.rules",
      block_version: "1.0.0",
      state: "completed",
      started_at: null,
      ended_at: null,
      duration_ms: null,
      rows_in: 4,
      rows_out: 4,
      error: null,
    },
  ],
  events: [],
  outputs: [],
};
const warning: QualityRuleResult = {
  node_id: "gate",
  node_position: 1,
  position: 0,
  rule_id: "pressure-limit",
  kind: "numeric_range",
  column_name: "reading",
  on_failure: "warn",
  status: "warning",
  passed_count: 2,
  failed_count: 2,
  row_indices: [0, 2],
};
const failure: QualityRuleResult = {
  ...warning,
  position: 1,
  rule_id: "required-limit",
  on_failure: "fail",
  status: "fail",
};
const passing: QualityRuleResult = {
  ...warning,
  status: "pass",
  passed_count: 4,
  failed_count: 0,
  row_indices: [],
};
const payload = (results: unknown[]) => ({
  schema_version: 1,
  run_id: runId,
  project_id: project,
  pipeline_id: pipeline,
  results,
});

function mount(run: RunDetail = detail) {
  const client = new QueryClient();
  const view = (value: RunDetail) => (
    <QueryClientProvider client={client}>
      <RunQuality run={value} />
    </QueryClientProvider>
  );
  const result = render(view(run));
  return (value: RunDetail) => result.rerender(view(value));
}

it.each([
  [[passing], "Quality checks passed", "Passed"],
  [[warning], "Quality warnings", "Warning"],
  [[warning, failure], "Quality checks failed", "Failed"],
] as const)(
  "distinguishes quality states with text and shows recorded rows",
  async (results, title, label) => {
    server.use(
      http.get(endpoint, () => HttpResponse.json(payload([...results]))),
    );
    mount();
    expect(await screen.findByText(title, { exact: true })).toBeVisible();
    const table = screen.getByRole("table", { name: "Quality rule results" });
    expect(
      within(table).getAllByRole("cell", { name: label }).length,
    ).toBeGreaterThan(0);
    if (label !== "Passed") {
      const row = within(table).getByRole("row", { name: /pressure-limit/ });
      expect(within(row).getByRole("cell", { name: "1, 3" })).toBeVisible();
      expect(within(row).getAllByRole("cell", { name: "2" })).toHaveLength(2);
    }
  },
);

it("waits for a terminal run and displays an empty report as unknown", async () => {
  let reads = 0;
  server.use(
    http.get(endpoint, () => {
      reads++;
      return HttpResponse.json(payload([]));
    }),
  );
  const update = mount({ ...detail, state: "running" });
  expect(
    screen.getByText("Quality results appear after the run finishes."),
  ).toBeVisible();
  expect(reads).toBe(0);
  update(detail);
  expect(
    await screen.findByText("No quality results were recorded."),
  ).toBeVisible();
  expect(reads).toBe(1);
  expect(screen.queryByText("Quality checks passed")).toBeNull();
});

it("does not publish a report for a different run", async () => {
  server.use(
    http.get(endpoint, () =>
      HttpResponse.json({
        ...payload([warning]),
        run_id: pipeline,
      }),
    ),
  );
  mount();
  expect(
    await screen.findByText(/Quality report is unavailable/),
  ).toBeVisible();
  expect(screen.queryByText("pressure-limit")).toBeNull();
});

it.each([
  [warning, warning],
  [{ ...warning, row_indices: [0, 4] }],
  [{ ...warning, row_indices: [2, 0] }],
  [{ ...warning, row_indices: [2, 2] }],
  [{ ...warning, failed_count: -1 }],
  [{ ...warning, status: "pass" }],
])("rejects inconsistent rule evidence", (...results) => {
  expect(() =>
    parseRunQuality(payload(results), project, pipeline, runId),
  ).toThrow();
});

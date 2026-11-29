// AI contribution: 50% or more AI-generated
import { expect, test } from "@playwright/test";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

test("author a rule, preview its failing rows and read the saved run report", async ({
  page,
  request,
}) => {
  const base =
    process.env.LPS_STANDALONE_API_URL || "http://127.0.0.1:8000/api/v1";
  const projectResponse = await request.post(`${base}/projects`, {
    data: { name: `Quality evidence ${Date.now()}` },
  });
  expect(projectResponse.status()).toBe(201);
  const project = await projectResponse.json();
  const pipeline = "Warn quality";
  const node = (id: string, block_id: string, config: object) => ({
    id,
    block_id,
    block_version: "1.0.0",
    config,
  });
  const edge = (from: string, to: string) => ({
    id: `${from}-${to}`,
    source: { node_id: from, port: "table" },
    target: { node_id: to, port: "table" },
  });
  const saved = await request.post(`${base}/projects/${project.id}/pipelines`, {
    data: {
      name: pipeline,
      definition: {
        schema_version: 1,
        nodes: [
          node("source", "source.csv", {
            resource_ref: "inputs/readings.csv",
            columns: ["reading"],
            types: ["integer"],
            nullable: [false],
          }),
          node("gate", "quality.rules", { rules: [] }),
          node("sink", "sink.csv", { resource_ref: "outputs/checked.csv" }),
        ],
        edges: [edge("source", "gate"), edge("gate", "sink")],
        layout: {
          positions: {
            source: { x: 0, y: 0 },
            gate: { x: 350, y: 0 },
            sink: { x: 700, y: 0 },
          },
        },
      },
    },
  });
  expect(saved.status()).toBe(201);
  const savedPipeline = await saved.json();
  const inputs = join(
    process.env.LPS_WORKSPACE_ROOT!,
    project.name,
    pipeline,
    "inputs",
  );
  mkdirSync(inputs, { recursive: true });
  writeFileSync(join(inputs, "readings.csv"), "reading\n10\n15\n20\n5\n");

  await page.goto(`/#/projects/${project.id}/builder`);
  await page
    .getByRole("button", { name: "Open Warn quality (revision 1)" })
    .click();
  await page.getByRole("button", { name: "Fit View", exact: true }).click();
  await page
    .locator('.react-flow__node[data-id="gate"]')
    .getByText("Quality Rules", { exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Add Quality Rules", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Add rule", exact: true }).click();
  await page
    .getByRole("textbox", { name: "Rule ID", exact: true })
    .fill("pressure-limit");
  await page
    .getByRole("textbox", { name: "Column", exact: true })
    .fill("reading");
  const max = page.getByRole("textbox", { name: "Maximum", exact: true });
  await max.fill("not-a-number");
  await expect(page.getByText(/Enter a finite number/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Run saved pipeline", exact: true }),
  ).toBeDisabled();
  const preview = page.getByRole("button", {
    name: "Preview selected node",
    exact: true,
  });
  const rejected = page.waitForResponse((response) =>
    response.url().endsWith("/pipelines/preview"),
  );
  await preview.click();
  expect((await rejected).status()).toBe(422);
  await max.fill("11");
  await preview.click();
  const sample = page.getByRole("region", {
    name: "Quality rules on this sample",
  });
  await expect(
    sample
      .getByRole("row", { name: /pressure-limit/ })
      .getByRole("cell", { name: "2, 3", exact: true }),
  ).toBeVisible();
  const history = await request.get(`${base}/runs`, {
    params: {
      project_id: project.id,
      pipeline_id: savedPipeline.id,
    },
  });
  expect((await history.json()).total).toBe(0);
  expect(existsSync(join(inputs, "..", "outputs", "checked.csv"))).toBe(false);
  const stillSaved = await request.get(
    `${base}/projects/${project.id}/pipelines/${savedPipeline.id}`,
  );
  expect(stillSaved.status()).toBe(200);
  expect((await stillSaved.json()).revision).toBe(1);
  await page
    .getByRole("button", { name: "Save pipeline", exact: true })
    .click();
  await expect(
    page.getByText("Pipeline saved.", { exact: true }),
  ).toBeVisible();
  const execution = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().endsWith("/execute"),
  );
  await page
    .getByRole("button", { name: "Run saved pipeline", exact: true })
    .click();
  const completed = await execution;
  expect(completed.status()).toBe(201);
  const outcome = await completed.json();
  expect(outcome.state).toBe("succeeded");

  const monitor = page.getByRole("region", {
    name: "Run monitoring",
    exact: true,
  });
  await expect(
    monitor.getByText(`Completed · Run ${outcome.run_id}`, { exact: true }),
  ).toBeVisible();
  const report = monitor.getByRole("region", {
    name: "Quality report",
    exact: true,
  });
  await expect(
    report.getByText("Quality warnings", { exact: true }),
  ).toBeVisible();
  const rule = report.getByRole("row", { name: /pressure-limit/ });
  await expect(
    rule.getByRole("cell", { name: "Warning", exact: true }),
  ).toBeVisible();
  await expect(rule.getByRole("cell", { name: "2", exact: true })).toHaveCount(
    2,
  );
  await expect(
    rule.getByRole("cell", { name: "2, 3", exact: true }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() =>
      page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    )
    .toBe(true);
});

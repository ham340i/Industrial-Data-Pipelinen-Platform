// AI contribution: 50% or more AI-generated
import { api } from "./client";
import { invalidResponse, object } from "./guards";
import { isProjectId } from "./projects";

export type QualityStatus = "pass" | "warning" | "fail";

export interface QualityRuleResult {
  node_id: string;
  node_position: number;
  position: number;
  rule_id: string;
  kind: string;
  column_name: string;
  on_failure: "warn" | "fail";
  status: QualityStatus;
  passed_count: number;
  failed_count: number;
  row_indices: number[];
}

const invalid = invalidResponse(
  "The API returned unsupported or mismatched quality evidence.",
);
const count = (value: unknown): value is number =>
  typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
const text = (value: unknown): value is string =>
  typeof value === "string" && value.length > 0;

function validSamples(rows: unknown, passed: number, failed: number): boolean {
  const total = passed + failed;
  if (
    !count(total) ||
    !Array.isArray(rows) ||
    rows.length !== Math.min(failed, 20)
  )
    return false;
  let previous = -1;
  for (const row of rows) {
    if (!count(row) || row <= previous || row >= total) return false;
    previous = row;
  }
  return true;
}

function validRule(value: unknown): value is QualityRuleResult {
  if (!object(value)) return false;
  const labels = [value.node_id, value.rule_id, value.kind, value.column_name];
  if (
    !labels.every(text) ||
    !count(value.node_position) ||
    !count(value.position)
  )
    return false;
  const { on_failure, passed_count, failed_count, row_indices } = value;
  if (!count(passed_count) || !count(failed_count)) return false;
  if (on_failure !== "warn" && on_failure !== "fail") return false;
  const failure = on_failure === "warn" ? "warning" : "fail";
  return (
    value.status === (failed_count === 0 ? "pass" : failure) &&
    validSamples(row_indices, passed_count, failed_count)
  );
}

export function parseRunQuality(
  value: unknown,
  projectId: string,
  pipelineId: string,
  runId: string,
): QualityRuleResult[] {
  if (
    !object(value) ||
    value.schema_version !== 1 ||
    value.run_id !== runId ||
    value.project_id !== projectId ||
    value.pipeline_id !== pipelineId ||
    !Array.isArray(value.results)
  )
    return invalid();
  const results: QualityRuleResult[] = [];
  const positions = new Set<string>();
  for (const rule of value.results) {
    if (!validRule(rule)) return invalid();
    const key = `${rule.node_position}:${rule.position}`;
    if (positions.has(key)) return invalid();
    positions.add(key);
    results.push(rule);
  }
  return results;
}

export async function getRunQuality(
  projectId: string,
  pipelineId: string,
  runId: string,
  signal?: AbortSignal,
): Promise<QualityRuleResult[]> {
  if (![projectId, pipelineId, runId].every(isProjectId)) return invalid();
  const { data } = await api.get<unknown>(`/runs/${runId}/quality`, { signal });
  return parseRunQuality(data, projectId, pipelineId, runId);
}

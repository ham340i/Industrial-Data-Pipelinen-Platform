// AI contribution: 50% or more AI-generated
import type { Configuration, JsonValue } from "./schema";

export const ruleKinds = [
  ["numeric_range", "Numeric range"],
  ["date_range", "Date range"],
  ["pattern", "Pattern"],
  ["allowed_values", "Allowed values"],
  ["uniqueness", "Uniqueness"],
] as const;
export type RuleKind = (typeof ruleKinds)[number][0];
export type RuleField =
  | "id"
  | "column"
  | "kind"
  | "on_failure"
  | "minimum"
  | "maximum"
  | "pattern"
  | "values";
export type QualityRule = Configuration & { kind: RuleKind };

const recognizedFields = new Set<RuleField>([
  "id",
  "column",
  "kind",
  "on_failure",
  "minimum",
  "maximum",
  "pattern",
  "values",
]);

export const rulePath = (index: number, field: RuleField) =>
  `rules.${index}.${field}`;
export const isRuleKind = (value: unknown): value is RuleKind =>
  ruleKinds.some(([kind]) => kind === value);
const isRecord = (value: unknown): value is Configuration =>
  typeof value === "object" && value !== null && !Array.isArray(value);

export function readRules(value: JsonValue | undefined): QualityRule[] | null {
  if (value === undefined) return [];
  if (!Array.isArray(value)) return null;
  if (!value.every((rule) => isRecord(rule) && isRuleKind(rule.kind)))
    return null;
  return value as QualityRule[];
}

export function changeKind(rule: QualityRule, kind: RuleKind): QualityRule {
  const common = {
    id: rule.id ?? "",
    column: rule.column ?? "",
    on_failure: rule.on_failure ?? "warn",
    kind,
  };
  if (kind === "pattern") return { ...common, pattern: "" };
  if (kind === "allowed_values") return { ...common, values: [] };
  return common;
}

export function newRule(rules: QualityRule[]): QualityRule {
  const names = new Set(rules.map((rule) => rule.id));
  let suffix = rules.length + 1;
  while (names.has(`rule-${suffix}`)) suffix++;
  return {
    kind: "numeric_range",
    id: `rule-${suffix}`,
    column: "",
    on_failure: "warn",
  };
}

function numericInput(text: string): number | string {
  if (!/^[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text)) return text;
  const value = Number(text);
  if (!Number.isFinite(value)) return text;
  if (Number.isInteger(value) && !Number.isSafeInteger(value)) return text;
  return value;
}

function scalar(value: unknown): boolean {
  if (typeof value === "number")
    return (
      Number.isFinite(value) &&
      (!Number.isInteger(value) || Number.isSafeInteger(value))
    );
  return (
    value === null || typeof value === "string" || typeof value === "boolean"
  );
}

function scalarList(value: unknown): value is JsonValue[] {
  return Array.isArray(value) && value.every(scalar);
}

function valuesInput(text: string): JsonValue {
  try {
    const value: unknown = JSON.parse(text);
    if (scalarList(value)) return value;
  } catch {
    // Keep an incomplete edit in the graph so validity describes what is shown.
  }
  return text;
}

export function ruleInput(
  kind: RuleKind,
  field: RuleField,
  raw: string,
): JsonValue {
  if (field === "values") return valuesInput(raw);
  if (field !== "minimum" && field !== "maximum") return raw;
  const text = raw.trim();
  if (!text) return null;
  return kind === "numeric_range" ? numericInput(text) : text;
}

function calendarDate(value: JsonValue | undefined): boolean {
  if (
    typeof value !== "string" ||
    !/^\d{4}-\d{2}-\d{2}$/.test(value) ||
    value.startsWith("0000-")
  )
    return false;
  const date = new Date(`${value}T00:00:00Z`);
  return (
    Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
  );
}

function boundError(
  rule: QualityRule,
  field: "minimum" | "maximum",
): string | undefined {
  const value = rule[field];
  if (rule.minimum == null && rule.maximum == null && field === "minimum")
    return "Enter at least one bound.";
  if (value == null) return undefined;
  if (rule.kind === "numeric_range" && typeof value !== "number")
    return "Enter a finite number. Use whole numbers within the safe integer range.";
  if (rule.kind === "date_range" && !calendarDate(value))
    return "Enter a calendar date in YYYY-MM-DD format.";
  const { minimum, maximum } = rule;
  if (field === "maximum" && boundsInverted(minimum, maximum))
    return "Maximum must be at least minimum.";
  return undefined;
}

function boundsInverted(
  minimum: JsonValue | undefined,
  maximum: JsonValue | undefined,
) {
  if (typeof minimum === "number" && typeof maximum === "number")
    return minimum > maximum;
  return (
    calendarDate(minimum) &&
    calendarDate(maximum) &&
    String(minimum) > String(maximum)
  );
}

export function ruleError(
  rule: QualityRule,
  field: RuleField,
  duplicate: boolean,
): string | undefined {
  if (field === "minimum" || field === "maximum")
    return boundError(rule, field);
  if (field === "values" && !scalarList(rule.values))
    return "Enter a JSON list of strings, numbers, booleans or null.";
  if (field === "id" && duplicate) return "Use a unique rule ID.";
  if (field === "id" || field === "column") {
    const value = rule[field];
    if (typeof value !== "string" || !value.trim()) return "Enter a value.";
    if (field === "id" && value.length > 128)
      return "Use an ID of at most 128 characters.";
  }
  return undefined;
}

function defaultField(kind: string): RuleField {
  if (kind === "numeric_range" || kind === "date_range") return "maximum";
  if (kind === "pattern") return "pattern";
  if (kind === "allowed_values") return "values";
  return "id";
}

export function qualityFieldPath(path: string | null): string | null {
  if (!path) return null;
  const [section, index, first, last] = path.split(".");
  if (section !== "rules" || !/^\d+$/.test(index ?? "")) return null;
  const field = (last ?? first) as RuleField;
  if (recognizedFields.has(field)) return `rules.${index}.${field}`;
  return `rules.${index}.${defaultField(first)}`;
}

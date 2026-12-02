// AI contribution: 50% or more AI-generated
import { Alert, Button, Stack, TextField, Typography } from "@mui/material";
import {
  changeKind,
  isRuleKind,
  newRule,
  qualityFieldPath,
  ruleError,
  ruleInput,
  ruleKinds,
  rulePath,
  type QualityRule,
  type RuleField,
} from "./qualityRules";

const labels: Record<RuleField, string> = {
  id: "Rule ID",
  column: "Column",
  kind: "Rule type",
  on_failure: "On failure",
  minimum: "Minimum",
  maximum: "Maximum",
  pattern: "Regular expression",
  values: "Allowed values",
};
const severities = [
  ["warn", "Warn"],
  ["fail", "Fail"],
] as const;
const always: RuleField[] = ["id", "column", "kind", "on_failure"];
const options = {
  numeric_range: ["minimum", "maximum"],
  date_range: ["minimum", "maximum"],
  pattern: ["pattern"],
  allowed_values: ["values"],
  uniqueness: [],
} as const satisfies Record<QualityRule["kind"], readonly RuleField[]>;

type Messages = Record<string, string[]>;
function mappedErrors(errors: Messages, stale: boolean): Messages {
  const result: Messages = {};
  for (const [key, messages] of Object.entries(errors)) {
    const field = qualityFieldPath(key) ?? "rules";
    const rendered = stale
      ? messages.map((message) => `Previous: ${message}`)
      : messages;
    (result[field] ??= []).push(...rendered);
  }
  return result;
}

type RuleControlProps = {
  rule: QualityRule;
  index: number;
  field: RuleField;
  errors: Messages;
  disabled: boolean;
  duplicate: boolean;
  onChange: (rule: QualityRule) => void;
};

const choicesFor = (field: RuleField) =>
  field === "kind"
    ? ruleKinds
    : field === "on_failure"
      ? severities
      : undefined;
const fieldHint = (field: RuleField) =>
  field === "values" ? 'JSON list, for example ["ready", 7, null]' : undefined;

function fieldText(value: QualityRule[RuleField]): string {
  if (value == null) return "";
  return Array.isArray(value) ? JSON.stringify(value) : String(value);
}

function editedRule(
  rule: QualityRule,
  field: RuleField,
  raw: string,
): QualityRule {
  if (field === "kind" && isRuleKind(raw)) return changeKind(rule, raw);
  return { ...rule, [field]: ruleInput(rule.kind, field, raw) };
}

function RuleControl({
  rule,
  index,
  field,
  errors,
  disabled,
  duplicate,
  onChange,
}: RuleControlProps) {
  const path = rulePath(index, field);
  const choices = choicesFor(field);
  const problem = [ruleError(rule, field, duplicate), ...(errors[path] ?? [])]
    .filter(Boolean)
    .join(" ");
  return (
    <TextField
      label={labels[field]}
      select={Boolean(choices)}
      fullWidth
      disabled={disabled}
      value={fieldText(rule[field])}
      slotProps={{
        select: { native: true },
        htmlInput: { "data-config-field": path },
      }}
      error={Boolean(problem)}
      helperText={problem || fieldHint(field)}
      onChange={(event) =>
        onChange(editedRule(rule, field, event.target.value))
      }
    >
      {choices?.map(([key, label]) => (
        <option key={key} value={key}>
          {label}
        </option>
      ))}
    </TextField>
  );
}

type RuleRowProps = Omit<RuleControlProps, "field"> & { onRemove: () => void };
function RuleRow({ onRemove, ...control }: RuleRowProps) {
  const number = control.index + 1;
  return (
    <Stack
      component="fieldset"
      spacing={1.5}
      sx={{ minWidth: 0, m: 0, p: 2, border: 1, borderColor: "divider" }}
    >
      <Typography component="legend" variant="subtitle2">
        Rule {number}
      </Typography>
      {[...always, ...options[control.rule.kind]].map((field) => (
        <RuleControl key={field} {...control} field={field} />
      ))}
      <Button disabled={control.disabled} onClick={onRemove}>
        Remove rule {number}
      </Button>
    </Stack>
  );
}

export function QualityRulesFields({
  rules,
  serverErrors,
  staleDiagnostics,
  disabled,
  onChange,
}: {
  rules: QualityRule[];
  serverErrors: Messages;
  staleDiagnostics: boolean;
  disabled: boolean;
  onChange: (rules: QualityRule[]) => void;
}) {
  const errors = mappedErrors(serverErrors, staleDiagnostics);
  const reportError = errors.rules?.join(" ");
  return (
    <>
      {reportError && <Alert severity="warning">{reportError}</Alert>}
      {rules.length === 0 && (
        <Typography>Add at least one quality rule.</Typography>
      )}
      {rules.map((rule, index) => (
        <RuleRow
          key={index}
          rule={rule}
          index={index}
          errors={errors}
          disabled={disabled}
          duplicate={rules.some(
            (other, position) => position !== index && other.id === rule.id,
          )}
          onChange={(next) =>
            onChange(
              rules.map((item, position) => (position === index ? next : item)),
            )
          }
          onRemove={() =>
            onChange(rules.filter((_, position) => position !== index))
          }
        />
      ))}
      <Button
        disabled={disabled}
        onClick={() => onChange([...rules, newRule(rules)])}
      >
        Add rule
      </Button>
    </>
  );
}

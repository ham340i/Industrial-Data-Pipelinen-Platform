// AI contribution: 50% or more AI-generated
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it } from "vitest";
import {
  BlockConfigPanel,
  type BlockConfigPanelProps,
} from "./BlockConfigPanel";
import type { Configuration } from "./schema";

const selected = { nodeId: "gate", blockId: "quality.rules", version: "1.0.0" };
const registry = {
  status: "ready",
  blocks: [
    {
      block_id: "quality.rules",
      version: "1.0.0",
      name: "Quality Rules",
      config_schema: {
        type: "object",
        properties: { rules: { type: "array" } },
      },
    },
  ],
} as const;

type Props = Pick<
  BlockConfigPanelProps,
  "focusRequest" | "serverErrors" | "disabled"
> & {
  initial?: Configuration;
};
function Editor({ initial = {}, ...props }: Props) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <BlockConfigPanel
        selected={selected}
        registry={{ ...registry, blocks: [...registry.blocks] }}
        value={value}
        onChange={(_, next) => setValue(next)}
        {...props}
      />
      <output aria-label="Graph draft">{JSON.stringify(value)}</output>
    </>
  );
}

const config = () =>
  JSON.parse(screen.getByLabelText("Graph draft").textContent ?? "{}");
const containing = (rule: Configuration): Configuration => ({ rules: [rule] });

it("authors a numeric rule with exact decimal input and reports inverted bounds", async () => {
  const user = userEvent.setup();
  render(<Editor />);
  await user.click(screen.getByRole("button", { name: "Add rule" }));
  await user.type(screen.getByRole("textbox", { name: "Column" }), "reading");
  await user.type(screen.getByRole("textbox", { name: "Minimum" }), "3.25");
  const maximum = screen.getByRole("textbox", { name: "Maximum" });
  await user.type(maximum, "2");
  expect(screen.getByText("Maximum must be at least minimum.")).toBeVisible();
  await user.clear(maximum);
  await user.type(maximum, "5.75");
  await user.selectOptions(
    screen.getByRole("combobox", { name: "On failure" }),
    "fail",
  );
  expect(config()).toEqual(
    containing({
      id: "rule-1",
      column: "reading",
      kind: "numeric_range",
      on_failure: "fail",
      minimum: 3.25,
      maximum: 5.75,
    }),
  );
});

it("edits date, pattern, allowed-value and uniqueness forms using the saved rule keys", async () => {
  const user = userEvent.setup();
  const common = { id: "condition", column: "stage", on_failure: "warn" };
  render(
    <Editor
      initial={containing({ ...common, kind: "numeric_range", minimum: 1 })}
    />,
  );
  const kind = screen.getByRole("combobox", { name: "Rule type" });
  await user.selectOptions(kind, "date_range");
  const date = screen.getByRole("textbox", { name: "Minimum" });
  fireEvent.change(date, { target: { value: "2025-02-29" } });
  expect(
    screen.getByText("Enter a calendar date in YYYY-MM-DD format."),
  ).toBeVisible();
  fireEvent.change(date, { target: { value: "2024-02-29" } });
  expect(config()).toEqual(
    containing({ ...common, kind: "date_range", minimum: "2024-02-29" }),
  );
  await user.selectOptions(kind, "pattern");
  fireEvent.change(
    screen.getByRole("textbox", { name: "Regular expression" }),
    { target: { value: "^ok$" } },
  );
  expect(config()).toEqual(
    containing({ ...common, kind: "pattern", pattern: "^ok$" }),
  );
  await user.selectOptions(kind, "allowed_values");
  fireEvent.change(screen.getByRole("textbox", { name: "Allowed values" }), {
    target: { value: '["ready", 2, false, null]' },
  });
  expect(config()).toEqual(
    containing({
      ...common,
      kind: "allowed_values",
      values: ["ready", 2, false, null],
    }),
  );
  await user.selectOptions(kind, "uniqueness");
  expect(config()).toEqual(containing({ ...common, kind: "uniqueness" }));
  await user.click(screen.getByRole("button", { name: "Remove rule 1" }));
  expect(config()).toEqual({ rules: [] });
});

it("maps the backend's nested pattern diagnostic to the input and focuses it", () => {
  const field = "rules.0.pattern.pattern";
  render(
    <Editor
      initial={containing({
        id: "format",
        column: "reading",
        kind: "pattern",
        on_failure: "warn",
        pattern: "[",
      })}
      serverErrors={{ [field]: ["Use a valid Polars regular expression."] }}
      focusRequest={{ nodeId: "gate", field }}
    />,
  );
  const input = screen.getByRole("textbox", { name: "Regular expression" });
  expect(input).toHaveFocus();
  expect(input).toHaveAccessibleDescription(
    "Use a valid Polars regular expression.",
  );
  expect(input).toHaveAttribute("aria-invalid", "true");
  expect(config().rules[0].pattern).toBe("[");
});

it("keeps unusable saved rules intact", () => {
  const initial = { rules: [{ kind: "unavailable_kind", id: "existing" }] };
  render(<Editor initial={initial} />);
  expect(screen.getByText(/cannot be edited safely/)).toBeVisible();
  expect(config()).toEqual(initial);
});

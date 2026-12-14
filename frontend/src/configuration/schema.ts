// AI contribution: 50% or more AI-generated
export type JsonValue =
  null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue };
export type Configuration = Record<string, JsonValue>;
type Schema = Record<string, unknown>;
export interface ConfigField {
  name: string;
  label: string;
  description?: string;
  format?: string;
  type: "string" | "integer" | "number" | "boolean" | "array" | "object";
  nullable: boolean;
  required: boolean;
  schema: Schema;
}
export interface ConfigIssue {
  field?: string;
  message: string;
}
const forbidden = new Set([
  "password",
  "passwd",
  "secret",
  "secrets",
  "credential",
  "credentials",
  "token",
  "accesstoken",
  "refreshtoken",
  "apikey",
  "connectionstring",
  "dsn",
  "username",
  "path",
  "localpath",
  "absolutepath",
  "workspacepath",
  "filepath",
  "outputpath",
  "secretref",
  "secretreference",
  "prototype",
  "constructor",
  "proto",
]);
const normalized = (key: string) => key.toLowerCase().replace(/[^a-z0-9]/g, "");
const object = (value: unknown): value is Schema =>
  value !== null && typeof value === "object" && !Array.isArray(value);

function assertPublicObject(value: Schema, depth: number) {
  const prototype = Object.getPrototypeOf(value);
  if (prototype !== Object.prototype && prototype !== null)
    throw new Error("Configuration must contain plain JSON objects.");
  for (const [key, item] of Object.entries(value)) {
    if (forbidden.has(normalized(key)))
      throw new Error("Use resource references instead of credential fields.");
    assertPublic(item, depth + 1);
  }
}

export function assertPublic(
  value: unknown,
  depth = 0,
): asserts value is JsonValue {
  if (depth > 20) throw new Error("Configuration is too deeply nested.");
  if (typeof value === "string" && /^(?:[/\\]|[A-Za-z]:|file:)/i.test(value))
    throw new Error(
      "Use logical resource references instead of absolute paths.",
    );
  if (value === null || typeof value === "boolean" || typeof value === "string")
    return;
  if (typeof value === "number" && Number.isFinite(value)) return;
  if (Array.isArray(value)) {
    value.forEach((item) => assertPublic(item, depth + 1));
    return;
  }
  if (object(value)) {
    assertPublicObject(value, depth);
    return;
  }
  throw new Error("Configuration must contain finite JSON values.");
}

const allowed = new Set([
  "type",
  "format",
  "title",
  "description",
  "default",
  "enum",
  "const",
  "minimum",
  "maximum",
  "exclusiveMinimum",
  "exclusiveMaximum",
  "minLength",
  "maxLength",
  "minItems",
  "maxItems",
  "uniqueItems",
  "items",
  "anyOf",
  "properties",
  "required",
  "additionalProperties",
]);

function nullableFieldSchema(input: Schema, choices: unknown[]) {
  const nonNull = choices.filter(
    (choice) => !object(choice) || choice.type !== "null",
  );
  if (choices.length !== 2 || nonNull.length !== 1 || !object(nonNull[0]))
    throw new Error("This union schema is not supported.");
  const nullChoice = choices.find(
    (choice) => object(choice) && choice.type === "null",
  ) as Schema;
  const variant = nonNull[0];
  if (
    input.type !== undefined ||
    variant.anyOf !== undefined ||
    Object.keys(nullChoice).some(
      (key) => !["type", "title", "description"].includes(key),
    ) ||
    (input.enum !== undefined && variant.enum !== undefined) ||
    (input.const !== undefined && variant.const !== undefined)
  )
    throw new Error("This composed union is not supported.");
  const nullable =
    (!Array.isArray(input.enum) || input.enum.includes(null)) &&
    (input.const === undefined || input.const === null);
  const schema = { ...input, ...variant };
  delete schema.anyOf;
  return { schema, nullable };
}

function validateFieldType(schema: Schema) {
  if (Object.keys(schema).some((key) => !allowed.has(key)))
    throw new Error("This field uses an unsupported schema rule.");
  if (schema.format !== undefined && typeof schema.format !== "string")
    throw new Error("A field format is invalid.");
  if (
    !["string", "integer", "number", "boolean", "array", "object"].includes(
      String(schema.type),
    )
  )
    throw new Error("This field type is not supported.");
  if (schema.type === "object") {
    if (!object(schema.properties) || schema.additionalProperties !== false)
      throw new Error("Only closed configuration objects are supported.");
    fieldsFromSchema(schema);
  }
  if (schema.type === "array") {
    const item = fieldSchema(schema.items);
    if (item.schema.type === "array")
      throw new Error("Nested arrays are not supported.");
  }
}

function validateSchemaChoices(schema: Schema) {
  if (
    schema.enum !== undefined &&
    (!Array.isArray(schema.enum) || schema.enum.length === 0)
  )
    throw new Error("The enum schema is invalid.");
  if (
    Array.isArray(schema.enum) &&
    schema.enum.some(
      (option) =>
        option !== null &&
        !["string", "number", "boolean"].includes(typeof option),
    )
  )
    throw new Error("Only scalar enum choices are supported.");
  if (
    schema.const !== undefined &&
    schema.const !== null &&
    !["string", "number", "boolean"].includes(typeof schema.const)
  )
    throw new Error("Only scalar fixed values are supported.");
}

function validateSchemaConstraints(schema: Schema) {
  for (const key of [
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
  ]) {
    if (
      schema[key] !== undefined &&
      (typeof schema[key] !== "number" || !Number.isFinite(schema[key]))
    )
      throw new Error("A schema constraint is invalid.");
  }
  for (const key of ["minLength", "maxLength", "minItems", "maxItems"])
    if (
      schema[key] !== undefined &&
      (!Number.isInteger(schema[key]) || (schema[key] as number) < 0)
    )
      throw new Error("A schema size constraint is invalid.");
  if (
    schema.uniqueItems !== undefined &&
    typeof schema.uniqueItems !== "boolean"
  )
    throw new Error("A uniqueness constraint is invalid.");
}

function fieldSchema(input: unknown): { schema: Schema; nullable: boolean } {
  if (!object(input)) throw new Error("A field schema is invalid.");
  if (input.anyOf !== undefined && !Array.isArray(input.anyOf))
    throw new Error("This union schema is invalid.");
  const field = Array.isArray(input.anyOf)
    ? nullableFieldSchema(input, input.anyOf)
    : { schema: input, nullable: false };
  validateFieldType(field.schema);
  validateSchemaChoices(field.schema);
  validateSchemaConstraints(field.schema);
  return field;
}

// Registry references are local definitions only; cycles and expansion are bounded.
function resolveDefinitions(input: unknown): unknown {
  const definitions = object(input) && object(input.$defs) ? input.$defs : {};
  let remaining = 5000;
  function visit(value: unknown, trail: string[] = [], depth = 0): unknown {
    if (--remaining < 0) throw new Error("Schema expansion is too large.");
    if (depth > 20) throw new Error("Schema is too deeply nested.");
    if (Array.isArray(value))
      return value.map((v) => visit(v, trail, depth + 1));
    if (!object(value)) return value;
    if (value.$ref !== undefined) {
      const ref = value.$ref;
      if (
        typeof ref !== "string" ||
        !/^#\/\$defs\/[A-Za-z0-9_]+$/.test(ref) ||
        trail.includes(ref)
      )
        throw new Error(
          "Only nonrecursive local schema references are supported.",
        );
      const name = ref.slice("#/$defs/".length);
      if (!Object.hasOwn(definitions, name) || !object(definitions[name]))
        throw new Error("Schema definition is unavailable.");
      const { $ref: _, ...siblings } = value;
      void _;
      return visit(
        { ...definitions[name], ...siblings },
        [...trail, ref],
        depth + 1,
      );
    }
    return Object.fromEntries(
      Object.entries(value)
        .filter(([key]) => key !== "$defs")
        .map(([key, v]) => [key, visit(v, trail, depth + 1)]),
    );
  }
  return visit(input);
}

export function fieldsFromSchema(input: unknown): ConfigField[] {
  assertPublic(input);
  input = resolveDefinitions(input);
  if (!object(input) || input.type !== "object" || !object(input.properties))
    throw new Error("A configuration object schema is required.");
  const topAllowed = new Set([
    "type",
    "title",
    "description",
    "properties",
    "required",
    "additionalProperties",
  ]);
  if (
    Object.keys(input).some((key) => !topAllowed.has(key)) ||
    input.additionalProperties !== false
  )
    throw new Error("Only closed configuration object schemas are supported.");
  if (
    input.required !== undefined &&
    (!Array.isArray(input.required) ||
      input.required.some(
        (name) =>
          typeof name !== "string" ||
          !Object.hasOwn(input.properties as Schema, name),
      ))
  )
    throw new Error("Required fields are invalid.");
  return Object.entries(input.properties).map(([name, definition]) => {
    if (forbidden.has(normalized(name)))
      throw new Error(
        "Credential fields must be replaced by resource references.",
      );
    const { schema, nullable } = fieldSchema(definition);
    return {
      name,
      label: typeof schema.title === "string" ? schema.title : name,
      description:
        typeof schema.description === "string" ? schema.description : undefined,
      format: typeof schema.format === "string" ? schema.format : undefined,
      type: schema.type as ConfigField["type"],
      nullable,
      required: Array.isArray(input.required) && input.required.includes(name),
      schema,
    };
  });
}

function matchesFieldType(value: Exclude<JsonValue, null>, type: unknown) {
  switch (type) {
    case "integer":
      return typeof value === "number" && Number.isInteger(value);
    case "number":
      return typeof value === "number" && Number.isFinite(value);
    case "array":
      return Array.isArray(value);
    case "object":
      return object(value);
    default:
      return typeof value === type;
  }
}

function choiceError(value: JsonValue, schema: Schema): string | undefined {
  if (
    Array.isArray(schema.enum) &&
    !schema.enum.some(
      (option) => JSON.stringify(option) === JSON.stringify(value),
    )
  )
    return "Choose one of the supported values.";
  if (
    schema.const !== undefined &&
    JSON.stringify(schema.const) !== JSON.stringify(value)
  )
    return "This value must match the fixed schema value.";
}

function numberError(value: number, schema: Schema): string | undefined {
  if (typeof schema.minimum === "number" && value < schema.minimum)
    return `Use a value of at least ${schema.minimum}.`;
  if (typeof schema.maximum === "number" && value > schema.maximum)
    return `Use a value of at most ${schema.maximum}.`;
  if (
    typeof schema.exclusiveMinimum === "number" &&
    value <= schema.exclusiveMinimum
  )
    return `Use a value greater than ${schema.exclusiveMinimum}.`;
  if (
    typeof schema.exclusiveMaximum === "number" &&
    value >= schema.exclusiveMaximum
  )
    return `Use a value below ${schema.exclusiveMaximum}.`;
}

function stringError(value: string, schema: Schema): string | undefined {
  const length = Array.from(value).length;
  if (typeof schema.minLength === "number" && length < schema.minLength)
    return `Use at least ${schema.minLength} characters.`;
  if (typeof schema.maxLength === "number" && length > schema.maxLength)
    return `Use at most ${schema.maxLength} characters.`;
}

function listError(value: JsonValue[], schema: Schema): string | undefined {
  if (typeof schema.minItems === "number" && value.length < schema.minItems)
    return `Use at least ${schema.minItems} items.`;
  if (typeof schema.maxItems === "number" && value.length > schema.maxItems)
    return `Use at most ${schema.maxItems} items.`;
  if (
    schema.uniqueItems === true &&
    new Set(value.map((item) => JSON.stringify(item))).size !== value.length
  )
    return "Items must be unique.";
  const item = fieldSchema(schema.items);
  for (const entry of value) {
    const error = validValue(entry, item.schema, item.nullable);
    if (error) return `List item: ${error}`;
  }
}

function validValue(
  value: JsonValue,
  schema: Schema,
  nullable: boolean,
): string | undefined {
  if (value === null)
    return nullable ? undefined : "A value is required; null is not allowed.";
  if (!matchesFieldType(value, schema.type))
    return `Enter a valid ${String(schema.type)}.`;
  const error = choiceError(value, schema);
  if (error) return error;
  if (typeof value === "number") return numberError(value, schema);
  if (typeof value === "string") return stringError(value, schema);
  if (object(value) && schema.type === "object") {
    const [issue] = validateConfiguration(fieldsFromSchema(schema), value);
    if (issue)
      return `${issue.field ? `${issue.field}: ` : ""}${issue.message}`;
  }
  if (Array.isArray(value)) return listError(value, schema);
}

export function defaultsFor(fields: ConfigField[]): Configuration {
  return Object.fromEntries(
    fields
      .filter((field) => field.schema.default !== undefined)
      .map((field) => [
        field.name,
        structuredClone(field.schema.default) as JsonValue,
      ]),
  );
}

export function validateConfiguration(
  fields: ConfigField[],
  value: Configuration,
): ConfigIssue[] {
  try {
    assertPublic(value);
  } catch {
    return [
      {
        message: "Configuration must use finite, credential-free JSON values.",
      },
    ];
  }
  const issues: ConfigIssue[] = [];
  for (const key of Object.keys(value))
    if (!fields.some((field) => field.name === key))
      issues.push({ message: "Configuration contains an undeclared field." });
  for (const field of fields) {
    const entry = Object.hasOwn(value, field.name)
      ? value[field.name]
      : (field.schema.default as JsonValue | undefined);
    const message =
      entry === undefined
        ? field.required
          ? "This field is required."
          : undefined
        : validValue(entry, field.schema, field.nullable);
    if (message) issues.push({ field: field.name, message });
  }
  return issues;
}

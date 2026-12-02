// AI contribution: 50% or more AI-generated
import { useState } from "react";
import {
  Alert,
  Box,
  Stack,
  Tab,
  Tabs,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from "@mui/material";
import type { PreviewResult } from "../api/preview";
type ResultProps = { result: PreviewResult };
type ViewProps = ResultProps & { tab: string };
function PreviewSummary({ result }: ResultProps) {
  return (
    <>
      <Typography role="status">
        {result.sample_row_count} sampled rows ·{" "}
        {result.full_row_count === null
          ? "Full row count unknown"
          : result.full_count_scope === "file_metadata"
            ? `${result.full_row_count} total rows reported by file metadata`
            : `${result.full_row_count} rows in complete input`}
      </Typography>
      <Typography variant="body2">
        Leading rows in source order. Inspected {result.inspected_row_count}{" "}
        rows
        {result.truncated
          ? "; sample is truncated."
          : result.full_count_scope === "file_metadata"
            ? "; sampled all rows reported by file metadata."
            : "; reached the end of the input."}{" "}
        Null counts describe only the returned sample and do not establish
        whole-input quality.
      </Typography>
      <Typography variant="body2">
        {
          {
            declared: "Configured schema, checked against sampled rows.",
            header:
              "Header-based string schema. Columns may contain nulls; unsampled rows have not been validated.",
            sample:
              "Schema inferred from sampled rows. Columns may contain nulls; unsampled rows may have different types or keys.",
            file_metadata:
              "Schema reported by file metadata, checked against sampled rows. Unsampled data has not been validated.",
          }[result.schema_scope]
        }
      </Typography>
      <Typography variant="caption">
        Limits: {result.effective_limits.max_rows} rows /{" "}
        {result.effective_limits.max_cells} cells per step. Read{" "}
        {result.source_read_bytes} bytes in {result.elapsed_ms} ms across{" "}
        {result.evaluated_node_ids.length} nodes.
      </Typography>
    </>
  );
}
function SampleRow({
  result,
  row,
}: ResultProps & { row: PreviewResult["rows"][number] }) {
  return (
    <TableRow>
      {result.data_schema.columns.map((c) => (
        <TableCell
          key={c.name}
          sx={{ maxWidth: 280, overflowWrap: "anywhere" }}
        >
          {row[c.name] === null ? (
            <Box
              component="span"
              sx={{
                fontStyle: "italic",
                color: "text.secondary",
              }}
            >
              null
            </Box>
          ) : (
            String(row[c.name])
          )}
        </TableCell>
      ))}
    </TableRow>
  );
}
function SchemaRow({
  c,
}: {
  c: PreviewResult["data_schema"]["columns"][number];
}) {
  return (
    <TableRow>
      <TableCell>{c.name}</TableCell>
      <TableCell>{c.dtype}</TableCell>
      <TableCell>{c.nullable ? "Yes" : "No"}</TableCell>
    </TableRow>
  );
}
function NullRow({
  n,
  result,
}: ResultProps & { n: PreviewResult["nulls"][number] }) {
  return (
    <TableRow>
      <TableCell>{n.column}</TableCell>
      <TableCell>{n.null_count}</TableCell>
      <TableCell>{result.sample_row_count}</TableCell>
    </TableRow>
  );
}
function PreviewRows({ tab, result }: ViewProps) {
  if (tab === "sample")
    return result.rows.map((row, index) => (
      <SampleRow key={index} row={row} result={result} />
    ));
  if (tab === "schema")
    return result.data_schema.columns.map((c) => (
      <SchemaRow key={c.name} c={c} />
    ));
  return result.nulls.map((n) => (
    <NullRow key={n.column} n={n} result={result} />
  ));
}
function PreviewTable({ tab, result }: ViewProps) {
  return (
    <TableContainer tabIndex={0} sx={{ maxHeight: 360, maxWidth: "100%" }}>
      <Table size="small" stickyHeader aria-label={`Preview ${tab}`}>
        <TableHead>
          <TableRow>
            {(tab === "sample"
              ? result.data_schema.columns.map((c) => c.name)
              : tab === "schema"
                ? ["Column", "Type", "Nullable"]
                : ["Column", "Nulls in sample", "Sample rows"]
            ).map((name) => (
              <TableCell key={name}>{name}</TableCell>
            ))}
          </TableRow>
        </TableHead>

        <TableBody>
          <PreviewRows tab={tab} result={result} />
        </TableBody>
      </Table>
    </TableContainer>
  );
}
export function PreviewResults({ result }: ResultProps) {
  const [tab, setTab] = useState("sample");
  return (
    <Stack spacing={1}>
      <PreviewSummary result={result} />
      <Tabs
        value={tab}
        onChange={(_, value: string) => setTab(value)}
        aria-label="Preview views"
        variant="scrollable"
        allowScrollButtonsMobile
      >
        <Tab
          value="sample"
          label="Sample"
          id="preview-sample-tab"
          aria-controls="preview-sample-panel"
        />
        <Tab
          value="schema"
          label="Schema"
          id="preview-schema-tab"
          aria-controls="preview-schema-panel"
        />
        <Tab
          value="nulls"
          label="Null summary"
          id="preview-nulls-tab"
          aria-controls="preview-nulls-panel"
        />
      </Tabs>

      <Box
        role="tabpanel"
        id={`preview-${tab}-panel`}
        aria-labelledby={`preview-${tab}-tab`}
        sx={{ minWidth: 0 }}
      >
        {tab === "sample" && result.rows.length === 0 && (
          <Alert severity="info">
            No rows in this input. Open the Schema tab to inspect its columns.
          </Alert>
        )}
        <PreviewTable tab={tab} result={result} />
      </Box>
    </Stack>
  );
}

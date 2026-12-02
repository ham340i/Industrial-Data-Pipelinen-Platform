// AI contribution: 50% or more AI-generated
import { useQuery } from "@tanstack/react-query";
import {
  Alert,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from "@mui/material";
import { getRunQuality, type QualityRuleResult } from "./api/runQuality";
import { isActiveRun, type RunDetail } from "./api/runs";

const presentation = {
  pass: {
    label: "Passed",
    title: "Quality checks passed",
    severity: "success",
  },
  warning: { label: "Warning", title: "Quality warnings", severity: "warning" },
  fail: { label: "Failed", title: "Quality checks failed", severity: "error" },
} as const;

function summary(results: QualityRuleResult[]) {
  if (results.some((result) => result.status === "fail"))
    return presentation.fail;
  if (results.some((result) => result.status === "warning"))
    return presentation.warning;
  return presentation.pass;
}

function QualityResults({ results }: { results: QualityRuleResult[] }) {
  if (!results.length)
    return <Typography>No quality results were recorded.</Typography>;
  const overall = summary(results);
  return (
    <>
      <Alert severity={overall.severity}>{overall.title}</Alert>
      <TableContainer>
        <Table size="small" aria-label="Quality rule results">
          <TableHead>
            <TableRow>
              <TableCell>Rule</TableCell>
              <TableCell>Column</TableCell>
              <TableCell>Result</TableCell>
              <TableCell align="right">Passed</TableCell>
              <TableCell align="right">Failed</TableCell>
              <TableCell>Failing input rows</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {results.map((result) => (
              <TableRow key={`${result.node_position}:${result.position}`}>
                <TableCell
                  component="th"
                  scope="row"
                  sx={{ overflowWrap: "anywhere" }}
                >
                  {result.rule_id}
                  <Typography sx={{ display: "block" }} variant="caption">
                    {result.node_id} · {result.kind.replaceAll("_", " ")}
                  </Typography>
                </TableCell>
                <TableCell sx={{ overflowWrap: "anywhere" }}>
                  {result.column_name}
                </TableCell>
                <TableCell>{presentation[result.status].label}</TableCell>
                <TableCell align="right">{result.passed_count}</TableCell>
                <TableCell align="right">{result.failed_count}</TableCell>
                <TableCell>
                  {result.row_indices.map((index) => index + 1).join(", ") ||
                    "None"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </>
  );
}

export function RunQuality({ run }: { run: RunDetail }) {
  const active = isActiveRun(run.state);
  const hasRules = run.blocks.some(
    (block) => block.block_id === "quality.rules",
  );
  const report = useQuery({
    queryKey: ["run", run.project_id, run.pipeline_id, run.id, "quality"],
    queryFn: ({ signal }) =>
      getRunQuality(run.project_id, run.pipeline_id, run.id, signal),
    enabled: hasRules && !active,
    gcTime: 0,
    retry: false,
  });
  return (
    <Stack
      component="section"
      aria-label="Quality report"
      spacing={1.5}
      sx={{ minWidth: 0 }}
    >
      <Typography component="h3" variant="h3">
        Quality report
      </Typography>
      {!hasRules && <Typography>No quality results were recorded.</Typography>}
      {hasRules && active && (
        <Typography>Quality results appear after the run finishes.</Typography>
      )}
      {hasRules && !active && report.isPending && (
        <Typography role="status">Loading quality results…</Typography>
      )}
      {report.isError && (
        <Alert severity="warning">
          {report.data
            ? "Displayed quality results are stale."
            : "Quality report is unavailable."}{" "}
          Use Refresh runs to try again.
        </Alert>
      )}
      {report.data && <QualityResults results={report.data} />}
    </Stack>
  );
}

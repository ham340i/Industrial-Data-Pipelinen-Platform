// AI contribution: 50% or more AI-generated
import {
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from "@mui/material";
import type { QualityPreviewRule } from "./api/preview";

function SampleRuleRow({ rule }: { rule: QualityPreviewRule }) {
  const positions = rule.row_indices.map((index) => index + 1).join(", ");
  return (
    <TableRow>
      <TableCell component="th" scope="row" sx={{ overflowWrap: "anywhere" }}>
        {rule.rule_id}
      </TableCell>
      <TableCell sx={{ overflowWrap: "anywhere" }}>{rule.column}</TableCell>
      <TableCell>{rule.on_failure === "warn" ? "Warn" : "Fail"}</TableCell>
      <TableCell>{positions || "None"}</TableCell>
    </TableRow>
  );
}

export function QualitySample({ rules }: { rules: QualityPreviewRule[] }) {
  return (
    <Stack
      component="section"
      aria-label="Quality rules on this sample"
      spacing={1}
      sx={{ minWidth: 0 }}
    >
      <Typography component="h3" variant="subtitle1">
        Quality rules on this sample
      </Typography>
      <Typography variant="body2">
        Row numbers refer to the preview below. Uniqueness checks use this
        sample.
      </Typography>
      <TableContainer>
        <Table size="small" aria-label="Sample rule results">
          <TableHead>
            <TableRow>
              <TableCell>Rule</TableCell>
              <TableCell>Column</TableCell>
              <TableCell>On failure</TableCell>
              <TableCell>Failing sample rows</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {rules.map((rule, position) => (
              <SampleRuleRow key={position} rule={rule} />
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </Stack>
  );
}

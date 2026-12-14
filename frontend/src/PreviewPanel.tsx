// AI contribution: 50% or more AI-generated
import { useState } from "react";
import {
  Alert,
  Button,
  Paper,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { getBlocks, type BlockMetadata } from "./api/blocks";
import type { PreviewRequest } from "./api/preview";
import { useEditorStore } from "./state/editor";
import { semanticDefinition } from "./state/validation";
import { previewIdentity } from "./state/preview";
import { PreviewSession } from "./preview/PreviewSession";

function usePreviewControls(block: BlockMetadata) {
  const state = useEditorStore();
  const [rows, setRows] = useState("20");
  const [cells, setCells] = useState("2000");
  const outputs = block.outputs.filter((p) => p.kind === "data");
  const [output, setOutput] = useState(outputs[0]?.name ?? "");
  const port = outputs.some((p) => p.name === output)
    ? output
    : (outputs[0]?.name ?? "");
  const valid =
    Number.isInteger(Number(rows)) &&
    Number(rows) >= 1 &&
    Number(rows) <= 1000 &&
    Number.isInteger(Number(cells)) &&
    Number(cells) >= 1 &&
    Number(cells) <= 10000 &&
    !!port;
  const request: PreviewRequest = {
    pipeline_id: state.pipelineId,
    definition: semanticDefinition(state.nodes, state.edges),
    node_id: state.selectedNodeId!,
    output_port: port,
    limits: { max_rows: Number(rows), max_cells: Number(cells) },
  };
  return {
    state,
    rows,
    setRows,
    cells,
    setCells,
    outputs,
    output,
    setOutput,
    port,
    valid,
    request,
  };
}
function PreviewFields({
  controls,
}: {
  controls: ReturnType<typeof usePreviewControls>;
}) {
  const { port, setOutput, outputs, rows, setRows, cells, setCells } = controls;
  return (
    <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
      <TextField
        select
        label="Preview output"
        sx={{ minWidth: 160 }}
        value={port}
        onChange={(e) => setOutput(e.target.value)}
        slotProps={{ select: { native: true } }}
      >
        {outputs.map((p) => (
          <option key={p.name} value={p.name}>
            {p.name}
          </option>
        ))}
      </TextField>
      <TextField
        type="number"
        label="Preview rows"
        value={rows}
        onChange={(e) => setRows(e.target.value)}
        slotProps={{ htmlInput: { min: 1, max: 1000 } }}
        helperText="1–1,000"
      />
      <TextField
        type="number"
        label="Preview cells"
        value={cells}
        onChange={(e) => setCells(e.target.value)}
        slotProps={{ htmlInput: { min: 1, max: 10000 } }}
        helperText="1–10,000"
      />
    </Stack>
  );
}
function Controls({
  projectId,
  block,
}: {
  projectId: string;
  block: BlockMetadata;
}) {
  const controls = usePreviewControls(block);
  const { state, request, valid } = controls;
  return (
    <Stack spacing={2}>
      <Typography>
        {block.name} · CSV, JSON and Parquet paths through row-preserving
        transforms support bounded preview. Other upstream blocks report their
        limitations.
      </Typography>
      <PreviewFields controls={controls} />
      <PreviewSession
        key={previewIdentity(projectId, state.generation, request, state.busy)}
        projectId={projectId}
        request={request}
        disabled={!valid || state.busy}
      />
    </Stack>
  );
}

function usePreviewSelection() {
  const node = useEditorStore((s) =>
    s.nodes.find((n) => n.id === s.selectedNodeId),
  );
  const generation = useEditorStore((s) => s.generation);
  const catalog = useQuery({
    queryKey: ["blocks"],
    queryFn: ({ signal }) => getBlocks(signal),
    retry: false,
  });
  const block = catalog.data?.find(
    (b) =>
      b.block_id === node?.data.block_id &&
      b.version === node?.data.block_version,
  );
  return { node, generation, catalog, block };
}
function PreviewContent({
  selection,
  projectId,
}: {
  selection: ReturnType<typeof usePreviewSelection>;
  projectId: string | null;
}) {
  const { node, generation, catalog, block } = selection;
  if (!node)
    return <Typography>Select a node to preview its output.</Typography>;
  if (!projectId)
    return <Typography>Open a project to preview its local data.</Typography>;
  if (catalog.isPending)
    return <Typography role="status">Loading preview capabilities…</Typography>;
  if (catalog.isError)
    return (
      <Alert
        severity="error"
        action={
          <Button onClick={() => void catalog.refetch()}>
            Retry preview capabilities
          </Button>
        }
      >
        Cannot load preview capabilities.
      </Alert>
    );
  if (!block)
    return <Alert severity="warning">This block version is unavailable.</Alert>;
  if (!block.supports_preview)
    return (
      <Alert severity="info">
        {block.preview_reason ?? "Preview is not supported by this block."}
      </Alert>
    );
  return (
    <Controls
      key={`${projectId}:${generation}:${node.id}`}
      projectId={projectId}
      block={block}
    />
  );
}
export function PreviewPanel({ projectId }: { projectId: string | null }) {
  const selection = usePreviewSelection();
  return (
    <Paper
      component="section"
      aria-label="Selected-node preview"
      variant="outlined"
      sx={{ p: 2, minWidth: 0, overflow: "hidden" }}
    >
      <Typography component="h2" variant="h2" sx={{ mb: 2 }}>
        Selected-node preview
      </Typography>
      <PreviewContent selection={selection} projectId={projectId} />
    </Paper>
  );
}

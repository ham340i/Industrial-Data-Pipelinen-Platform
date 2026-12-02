// AI contribution: 50% or more AI-generated
import { Alert, Button, Stack, Typography } from "@mui/material";
import { usePipelineControls } from "./state/usePipelineControls";
type Controls = ReturnType<typeof usePipelineControls>;

function PipelineActions({ controls }: { controls: Controls }) {
  const { state, dirty, save, exportJSON } = controls;
  return (
    <>
      <Typography>
        {state.pipelineId
          ? `Revision ${state.revision} · ${dirty ? "Unsaved changes" : "Saved"}`
          : "New pipeline · Unsaved"}
      </Typography>
      <Stack direction="row" spacing={1}>
        <Button
          variant="contained"
          disabled={state.busy || !state.draftName.trim()}
          onClick={() => void save()}
        >
          Save pipeline
        </Button>
        <Button
          disabled={state.busy || !state.pipelineId || !state.draftName.trim()}
          onClick={() => void save(true)}
        >
          Save a copy
        </Button>
        <Button
          disabled={state.busy || dirty || !state.pipelineId}
          onClick={exportJSON}
        >
          Export JSON
        </Button>
      </Stack>
    </>
  );
}
function PipelineFeedback({ controls }: { controls: Controls }) {
  const { state, message } = controls;
  return (
    <>
      {state.busy && <Typography role="status">Working…</Typography>}
      {message && (
        <Alert
          severity={
            message === "Pipeline saved." || message === "Pipeline opened."
              ? "success"
              : "warning"
          }
        >
          {message}
        </Alert>
      )}
    </>
  );
}
function PipelineList({ controls }: { controls: Controls }) {
  const { state, list, open } = controls;
  return (
    <>
      <Typography component="h2" variant="h2">
        Saved pipelines
      </Typography>
      {list.isPending && <Typography>Loading pipelines…</Typography>}
      {list.isError && (
        <Alert
          severity="warning"
          action={
            <Button onClick={() => void list.refetch()}>Retry pipelines</Button>
          }
        >
          {list.error.message}
        </Alert>
      )}
      {list.data?.items.length === 0 && (
        <Typography>No saved pipelines yet.</Typography>
      )}
      {list.data?.items.map((p) => (
        <Button
          key={p.id}
          disabled={state.busy}
          onClick={() => void open(p.id)}
        >
          Open {p.name} (revision {p.revision})
        </Button>
      ))}
    </>
  );
}
function PipelinePagination({ controls }: { controls: Controls }) {
  const { list, state, offset, setOffset } = controls;
  return (
    <>
      {list.data && list.data.total > 20 && (
        <Stack direction="row">
          <Button
            disabled={offset === 0 || state.busy}
            onClick={() => setOffset(offset - 20)}
          >
            Previous pipelines
          </Button>
          <Button
            disabled={offset + 20 >= list.data.total || state.busy}
            onClick={() => setOffset(offset + 20)}
          >
            Next pipelines
          </Button>
        </Stack>
      )}
    </>
  );
}
export function PipelineControls({ projectId }: { projectId: string }) {
  const controls = usePipelineControls(projectId);
  return (
    <Stack spacing={2}>
      <PipelineActions controls={controls} />
      <PipelineFeedback controls={controls} />
      <PipelineList controls={controls} />
      <PipelinePagination controls={controls} />
      <Typography variant="body2">
        Change the pipeline name above and Save pipeline to rename it. Save a
        copy requires a different name.
      </Typography>
    </Stack>
  );
}

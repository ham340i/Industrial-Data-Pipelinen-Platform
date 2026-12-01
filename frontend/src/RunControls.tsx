// AI contribution: 50% or more AI-generated
import { Alert, Button, Stack, Typography } from "@mui/material";
import { RunResult } from "./RunResult";
import { ExecutionRequestError } from "./api/runs";
import { normalizeApiError } from "./api/client";
import { useRunExecution } from "./state/useRunExecution";

type Execution = ReturnType<typeof useRunExecution>;

function ExecutionActions({
  execution,
  canRun,
}: {
  execution: Execution;
  canRun: boolean;
}) {
  const { state, dirty, run, status, statusRef } = execution;
  return (
    <>
      <Button
        variant="contained"
        disabled={
          state.busy || dirty || !state.pipelineId || !state.revision || !canRun
        }
        onClick={() => void run()}
      >
        Run saved pipeline
      </Button>
      {(dirty || !state.pipelineId) && (
        <Typography>Save the current graph before running.</Typography>
      )}
      <Typography
        ref={statusRef}
        tabIndex={-1}
        role="status"
        aria-label="Execution status"
      >
        {status}
      </Typography>
    </>
  );
}

function ExecutionError({ execution }: { execution: Execution }) {
  const { visible, blockedNode, state, configure } = execution;
  const error = visible?.error;
  if (!error) return null;
  return (
    <Alert
      severity="error"
      action={
        blockedNode ? (
          <Button
            disabled={state.busy}
            onClick={() => configure(blockedNode, visible!.revision)}
          >
            Configure blocked node {blockedNode}
          </Button>
        ) : undefined
      }
    >
      {error.kind === "timeout"
        ? "The local API took too long to confirm execution."
        : error.message}{" "}
      Your saved pipeline is retained.
      {!(error instanceof ExecutionRequestError) && (
        <Typography>
          The request may have started a run. Check run history before starting
          another execution.
        </Typography>
      )}
    </Alert>
  );
}

function ResultReadError({ execution }: { execution: Execution }) {
  const { visible, detail, result, statusRef } = execution;
  if (!visible?.runId || !detail.isError) return null;
  return (
    <Alert
      severity="error"
      action={
        <Button
          onClick={() => {
            statusRef.current?.focus();
            void detail.refetch();
          }}
        >
          Retry run results
        </Button>
      }
    >
      {normalizeApiError(detail.error).message} Retrying results does not start
      another run. {result && "Showing the last loaded run results."}
    </Alert>
  );
}

function ExecutionEvidence({ execution }: { execution: Execution }) {
  const { result, matches, state, configure } = execution;
  if (!result) return null;
  return (
    <Stack spacing={1}>
      {!matches && (
        <Alert severity="info">
          These results belong to a different saved revision or draft. Your
          current edits are unchanged; configuration links are disabled.
        </Alert>
      )}
      <RunResult
        run={result}
        showStatus={false}
        showDownload={false}
        onInspect={
          matches && !state.busy
            ? (id) => configure(id, result.revision)
            : undefined
        }
      />
    </Stack>
  );
}

export function RunControls({ canRun }: { canRun: boolean }) {
  const execution = useRunExecution(canRun);
  return (
    <Stack spacing={2} aria-label="Pipeline execution">
      <ExecutionActions execution={execution} canRun={canRun} />
      <ExecutionError execution={execution} />
      <ResultReadError execution={execution} />
      <ExecutionEvidence execution={execution} />
    </Stack>
  );
}

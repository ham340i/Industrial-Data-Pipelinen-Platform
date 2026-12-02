// AI contribution: 50% or more AI-generated
import { useCallback, useRef, type Ref } from "react";
import { Alert, Button, Stack, Typography } from "@mui/material";
import { PreviewError, type PreviewRequest } from "../api/preview";
import { useEditorStore } from "../state/editor";
import { usePreview, type PreviewState } from "../state/preview";
import { PreviewResults } from "./PreviewResults";

function previewRecoveryAction(error: Error) {
  if (!(error instanceof PreviewError)) return null;
  if (
    [
      "workspace_required",
      "workspace_settings_unavailable",
      "workspace_project_folder",
    ].includes(error.code)
  )
    return <Button href="#/settings/workspace">Configure workspace</Button>;
  if (!error.nodeId) return null;
  return (
    <Button
      onClick={() =>
        useEditorStore.getState().focusConfiguration(error.nodeId!, error.field)
      }
    >
      Configure node
    </Button>
  );
}
function PreviewFailure({ error }: { error: Error }) {
  return (
    <Alert severity="error" action={previewRecoveryAction(error)}>
      {error.message}
      {error instanceof PreviewError && (
        <Typography variant="caption" component="div">
          {error.field ? `Field: ${error.field}. ` : ""}
          {error.port ? `Output: ${error.port}. ` : ""}Reference:{" "}
          {error.correlationId}
        </Typography>
      )}
    </Alert>
  );
}
interface ActionProps {
  state: PreviewState;
  disabled: boolean;
  refresh: () => Promise<void>;
  cancel: () => void;
  startRef: Ref<HTMLButtonElement>;
  restoreStartFocus: Ref<HTMLButtonElement>;
}
function PreviewActions({
  state,
  disabled,
  refresh,
  cancel,
  startRef,
  restoreStartFocus,
}: ActionProps) {
  return (
    <Stack direction="row" spacing={1}>
      <Button
        ref={startRef}
        variant="contained"
        disabled={disabled}
        aria-disabled={state.status === "loading" || undefined}
        onClick={() => {
          if (state.status !== "loading") void refresh();
        }}
      >
        {state.status === "success"
          ? "Refresh preview"
          : state.status === "error"
            ? "Retry preview"
            : "Preview selected node"}
      </Button>
      {state.status === "loading" && (
        <Button
          ref={restoreStartFocus}
          onClick={() => {
            cancel();
          }}
        >
          Cancel preview
        </Button>
      )}
    </Stack>
  );
}
export function PreviewSession({
  projectId,
  request,
  disabled,
}: {
  projectId: string;
  request: PreviewRequest;
  disabled: boolean;
}) {
  const { state, refresh, cancel } = usePreview(projectId, request);
  const startRef = useRef<HTMLButtonElement>(null);
  const restoreStartFocus = useCallback((button: HTMLButtonElement | null) => {
    if (!button) return;
    return () => {
      if (document.activeElement === button) startRef.current?.focus();
    };
  }, []);
  function cancelAndFocus() {
    cancel();
    startRef.current?.focus();
  }
  return (
    <Stack spacing={2}>
      <PreviewActions
        state={state}
        disabled={disabled}
        refresh={refresh}
        cancel={cancelAndFocus}
        startRef={startRef}
        restoreStartFocus={restoreStartFocus}
      />
      {state.status === "idle" && (
        <Typography>
          Preview the current selection to see its schema and a bounded sample.
        </Typography>
      )}
      {state.status === "loading" && (
        <Typography role="status">Reading bounded preview…</Typography>
      )}
      {state.status === "error" && <PreviewFailure error={state.error} />}
      {state.status === "success" && <PreviewResults result={state.result} />}
    </Stack>
  );
}

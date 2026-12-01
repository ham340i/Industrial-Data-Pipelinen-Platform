// AI contribution: 50% or more AI-generated
import { useRef, useState } from "react";
import {
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import {
  executePipeline,
  ExecutionRequestError,
  getRun,
  isActiveRun,
  type RunDetail,
} from "../api/runs";
import { normalizeApiError, type ApiError } from "../api/client";
import { fingerprint, useEditorStore } from "./editor";
import { semanticDefinition } from "./validation";

type Editor = ReturnType<typeof useEditorStore.getState>;
interface Attempt {
  projectId: string;
  pipelineId: string;
  generation: number;
  revision: number;
  semantic: string;
  pending: boolean;
  runId?: string;
  error?: ApiError;
}
const semantic = (state: Editor) =>
  JSON.stringify(semanticDefinition(state.nodes, state.edges));
const sameContext = (attempt: Attempt, state: Editor) =>
  attempt.projectId === state.projectId &&
  attempt.pipelineId === state.pipelineId &&
  attempt.generation === state.generation;
const sameDraft = (attempt: Attempt, state: Editor, revision: number) =>
  sameContext(attempt, state) &&
  attempt.revision === revision &&
  state.revision === revision &&
  attempt.semantic === semantic(state);
const isDirty = (state: Editor) =>
  state.savedFingerprint !==
  fingerprint(state.draftName, state.nodes, state.edges);

function createAttempt(start: Editor, canRun: boolean): Attempt | null {
  if (
    !start.projectId ||
    !start.pipelineId ||
    !start.revision ||
    start.busy ||
    !canRun ||
    isDirty(start)
  )
    return null;
  return {
    projectId: start.projectId,
    pipelineId: start.pipelineId,
    generation: start.generation,
    revision: start.revision,
    semantic: semantic(start),
    pending: true,
  };
}

async function submitAttempt(
  next: Attempt,
  current: () => boolean,
  setAttempt: (attempt: Attempt) => void,
  client: QueryClient,
) {
  try {
    const runId = await executePipeline(
      next.projectId,
      next.pipelineId,
      next.revision,
    );
    if (current()) setAttempt({ ...next, pending: false, runId });
  } catch (error) {
    if (current()) {
      setAttempt({ ...next, pending: false, error: normalizeApiError(error) });
      if (error instanceof ExecutionRequestError && error.status === 422)
        void client.invalidateQueries({ queryKey: ["validation"] });
    }
  } finally {
    if (current()) useEditorStore.getState().setBusy(false);
  }
}

function useExecutionAttempt(canRun: boolean) {
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const requestNumber = useRef(0);
  const statusRef = useRef<HTMLParagraphElement>(null);
  const client = useQueryClient();
  async function run() {
    const start = useEditorStore.getState();
    const next = createAttempt(start, canRun);
    if (!next) return;
    const number = ++requestNumber.current;
    const current = () =>
      number === requestNumber.current &&
      sameContext(next, useEditorStore.getState());
    statusRef.current?.focus();
    start.setBusy(true);
    setAttempt(next);
    await submitAttempt(next, current, setAttempt, client);
  }
  return { attempt, run, statusRef };
}

function useExecutionDetail(visible: Attempt | null, state: Editor) {
  return useQuery({
    queryKey: ["run", state.projectId, state.pipelineId, visible?.runId],
    queryFn: ({ signal }) =>
      getRun(state.projectId!, state.pipelineId!, visible!.runId!, signal),
    enabled: Boolean(visible?.runId),
    retry: false,
    gcTime: 0,
    refetchInterval: ({ state: { data } }) =>
      data && isActiveRun(data.state) ? 1000 : false,
  });
}

function executionStatus(
  visible: Attempt | null,
  result: RunDetail | undefined,
  loading: boolean,
) {
  if (visible?.pending) return "Starting saved pipeline.";
  if (result) return `Run ${result.state} · revision ${result.revision}`;
  if (visible?.runId)
    return loading
      ? "Loading run results."
      : "Run results could not be loaded.";
  return visible?.error ? "Execution request failed." : "No run requested.";
}

function blockedNode(visible: Attempt | null, state: Editor) {
  const error = visible?.error;
  if (!(error instanceof ExecutionRequestError) || !error.nodeId || !visible)
    return null;
  return sameDraft(visible, state, visible.revision) &&
    state.nodes.some((n) => n.id === error.nodeId)
    ? error.nodeId
    : null;
}

export function useRunExecution(canRun: boolean) {
  const state = useEditorStore();
  const { attempt, run, statusRef } = useExecutionAttempt(canRun);
  const visible = attempt && sameContext(attempt, state) ? attempt : null;
  const detail = useExecutionDetail(visible, state);
  const result = visible?.runId ? detail.data : undefined;
  const matches = Boolean(
    result && visible && sameDraft(visible, state, result.revision),
  );
  function configure(nodeId: string, revision: number) {
    const now = useEditorStore.getState();
    if (
      visible &&
      !now.busy &&
      sameDraft(visible, now, revision) &&
      now.nodes.some((n) => n.id === nodeId)
    )
      now.focusConfiguration(nodeId, null);
  }
  return {
    state,
    run,
    statusRef,
    visible,
    detail,
    result,
    matches,
    configure,
    dirty: isDirty(state),
    blockedNode: blockedNode(visible, state),
    status: executionStatus(visible, result, detail.isPending),
  };
}

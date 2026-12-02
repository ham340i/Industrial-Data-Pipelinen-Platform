// AI contribution: 50% or more AI-generated
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  listPipelines,
  openPipeline,
  savePipeline,
  type SavedPipeline,
} from "../api/pipelines";
import { fingerprint, useEditorStore } from "./editor";
import { serializeGraph } from "./graph";

type Editor = ReturnType<typeof useEditorStore.getState>;
const isDirty = (state: Editor) =>
  state.savedFingerprint !==
  fingerprint(state.draftName, state.nodes, state.edges);
const hasEdits = (state: Editor) =>
  isDirty(state) &&
  Boolean(
    state.draftName ||
    state.nodes.length ||
    state.edges.length ||
    state.pipelineId,
  );
function savedRevision(state: Editor, copy: boolean) {
  return !copy && state.pipelineId && state.revision
    ? { id: state.pipelineId, revision: state.revision }
    : undefined;
}

function usePipelineRequest(projectId: string) {
  const state = useEditorStore();
  const [message, setMessage] = useState<string | null>(null);
  const client = useQueryClient();
  async function perform(
    request: (start: Editor) => Promise<SavedPipeline>,
    success: string,
  ) {
    const start = useEditorStore.getState();
    if (start.busy || start.projectId !== projectId) return;
    const generation = start.generation;
    const isCurrent = () => {
      const now = useEditorStore.getState();
      return now.projectId === projectId && now.generation === generation;
    };
    start.setBusy(true);
    setMessage(null);
    try {
      const result = await request(start);
      if (isCurrent()) {
        useEditorStore.getState().setBusy(false);
        useEditorStore.getState().loadSaved(result);
        setMessage(success);
      }
      await client.invalidateQueries({
        queryKey: ["pipelines", state.workspaceKey, projectId],
      });
    } catch (error) {
      if (isCurrent())
        setMessage(
          error instanceof Error
            ? error.message
            : "Request failed. Your draft is retained.",
        );
    } finally {
      if (isCurrent()) useEditorStore.getState().setBusy(false);
    }
  }
  return { state, message, perform };
}

function usePipelineOperations(projectId: string) {
  const { state, message, perform } = usePipelineRequest(projectId);
  function save(copy = false) {
    return perform(
      (start) =>
        savePipeline(
          projectId,
          start.draftName,
          serializeGraph(start.nodes, start.edges),
          savedRevision(start, copy),
        ),
      "Pipeline saved.",
    );
  }
  function open(id: string) {
    const start = useEditorStore.getState();
    if (start.busy || start.projectId !== projectId) return;
    if (
      hasEdits(state) &&
      !window.confirm("Discard unsaved changes and open this pipeline?")
    )
      return;
    return perform(() => openPipeline(projectId, id), "Pipeline opened.");
  }
  function exportJSON() {
    const blob = new Blob(
      [JSON.stringify(serializeGraph(state.nodes, state.edges), null, 2)],
      { type: "application/json" },
    );
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "pipeline.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
  return { state, message, save, open, exportJSON, dirty: isDirty(state) };
}

export function usePipelineControls(projectId: string) {
  const operations = usePipelineOperations(projectId);
  const [offset, setOffset] = useState(0);
  const list = useQuery({
    queryKey: ["pipelines", operations.state.workspaceKey, projectId, offset],
    queryFn: ({ signal }) => listPipelines(projectId, offset, signal),
    retry: false,
  });
  return { ...operations, list, offset, setOffset };
}

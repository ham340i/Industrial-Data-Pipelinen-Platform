// AI contribution: 50% or more AI-generated
import { useEffect, useState } from "react";
import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import {
  getWorkspace,
  pickWorkspaceFolder,
  saveWorkspace,
  type WorkspaceStatus,
} from "../api/workspace";
import { getProject, getProjects } from "../api/projects";
import { listPipelines } from "../api/pipelines";
import { useEditorStore } from "./editor";

async function clearWorkspaceQueries(client: QueryClient) {
  await client.cancelQueries({ queryKey: ["workspace-settings"] });
  const scoped = new Set([
    "projects",
    "project",
    "pipelines",
    "runs",
    "run",
    "artifact",
  ]);
  const predicate = (q: { queryKey: readonly unknown[] }) =>
    scoped.has(String(q.queryKey[0]));
  await client.cancelQueries({ predicate });
  client.removeQueries({ predicate });
}
async function canRetainDraft(client: QueryClient, root: string | null) {
  const previousProject = useEditorStore.getState().projectId;
  if (!previousProject) return false;
  try {
    await client.fetchQuery({
      queryKey: ["project", root, previousProject],
      queryFn: ({ signal }) => getProject(previousProject, signal),
      retry: false,
    });
    return true;
  } catch {
    // The previous draft remains stored with its workspace.
    return false;
  }
}
async function refreshWorkspaceLists(client: QueryClient, root: string | null) {
  await client.fetchQuery({
    queryKey: ["projects", root, 0],
    queryFn: ({ signal }) => getProjects(0, signal),
  });
  const restoredProject = useEditorStore.getState().projectId;
  if (restoredProject)
    await client.fetchQuery({
      queryKey: ["pipelines", root, restoredProject, 0],
      queryFn: ({ signal }) => listPipelines(restoredProject, 0, signal),
    });
}
function useWorkspaceQuery() {
  const query = useQuery({
    queryKey: ["workspace-settings"],
    queryFn: getWorkspace,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  useEffect(() => {
    if (query.data)
      useEditorStore.getState().switchWorkspace(query.data.root_path);
  }, [query.data]);
  return query;
}
function useWorkspaceSave(
  onSaved: () => void,
  setRefreshError: (value: boolean) => void,
) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: saveWorkspace,
    onSuccess: async (value: WorkspaceStatus) => {
      await clearWorkspaceQueries(client);
      const retainDraft = await canRetainDraft(client, value.root_path);
      useEditorStore.getState().switchWorkspace(value.root_path, retainDraft);
      client.setQueryData(["workspace-settings"], value);
      onSaved();
      setRefreshError(false);
      try {
        await refreshWorkspaceLists(client, value.root_path);
      } catch {
        setRefreshError(true);
      }
    },
  });
}
export function useWorkspaceSettings() {
  const projectId = useEditorStore((state) => state.projectId);
  const [draft, setDraft] = useState<string | null>(null);
  const [refreshError, setRefreshError] = useState(false);
  const query = useWorkspaceQuery();
  const mutation = useWorkspaceSave(() => setDraft(null), setRefreshError);
  const picker = useMutation({
    mutationFn: pickWorkspaceFolder,
    retry: false,
    onSuccess: (selectedPath) => {
      if (selectedPath !== null) {
        setDraft(selectedPath);
        mutation.mutate(selectedPath);
      }
    },
  });
  const path = draft ?? query.data?.root_path ?? "";
  function changePath(value: string) {
    setDraft(value);
    mutation.reset();
    picker.reset();
  }
  function submit() {
    if (path.trim() && !mutation.isPending && !picker.isPending)
      mutation.mutate(path);
  }
  return {
    projectId,
    query,
    mutation,
    picker,
    path,
    refreshError,
    changePath,
    submit,
    source: query.data?.source,
    disabled: mutation.isPending || picker.isPending || query.isPending,
    savingOrPicking: mutation.isPending || picker.isPending,
  };
}

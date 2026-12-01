// AI contribution: 50% or more AI-generated
import { useState, useSyncExternalStore } from "react";
import {
  onlineManager,
  useIsFetching,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { listRuns } from "../api/runs";

export function useRunHistory(projectId: string, pipelineId: string) {
  const online = useSyncExternalStore(
    (notify) => onlineManager.subscribe(notify),
    () => onlineManager.isOnline(),
  );
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const runs = useQuery({
    queryKey: ["runs", projectId, pipelineId, offset],
    queryFn: ({ signal }) => listRuns(projectId, pipelineId, signal, offset),
    gcTime: 0,
    retry: false,
    refetchInterval: 2000,
  });
  const runId = selected ?? runs.data?.[0]?.id;
  const detailFetching = useIsFetching({
    queryKey: ["run", projectId, pipelineId, runId],
    exact: true,
  });
  async function refresh() {
    await Promise.all([
      runs.refetch(),
      ...(runId
        ? [
            queryClient.refetchQueries({
              queryKey: ["run", projectId, pipelineId, runId],
              exact: true,
              type: "active",
            }),
          ]
        : []),
    ]);
  }
  return {
    online,
    offset,
    setOffset,
    selected,
    setSelected,
    runs,
    runId,
    detailFetching,
    refresh,
  };
}

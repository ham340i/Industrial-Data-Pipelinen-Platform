// AI contribution: 50% or more AI-generated
import { useContext, useMemo } from "react";
import { Alert, Box, Button, Stack, Typography, useTheme } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import {
  Background,
  Controls,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { getBlocks } from "./api/blocks";
import type { Diagnostic } from "./api/validation";
import { useEditorStore } from "./state/editor";
import type { BlockNode } from "./state/graph";
import { markEdges, placeDiagnostics } from "./state/validation";
import { Catalog, NodeProblems, StaleDiagnostics } from "./canvas/context";
import { BlockCard } from "./canvas/BlockCard";
import { BlockLibrary } from "./canvas/BlockLibrary";
const nodeTypes = { block: BlockCard };

function useGraphCanvas(diagnostics: Diagnostic[]) {
  const state = useEditorStore();
  const theme = useTheme();
  const stale = useContext(StaleDiagnostics);
  const placed = useMemo(
    () => placeDiagnostics(diagnostics, state.nodes, state.edges),
    [diagnostics, state.nodes, state.edges],
  );
  // Highlighting is derived for display only; the stored draft is untouched.
  const edges = useMemo(
    () =>
      markEdges(
        state.edges,
        placed.byEdge,
        stale ? theme.palette.text.secondary : theme.palette.error.main,
        stale,
      ),
    [state.edges, placed, theme, stale],
  );
  const catalog = useQuery({
    queryKey: ["blocks"],
    queryFn: ({ signal }) => getBlocks(signal),
    retry: false,
  });
  const blocks = catalog.data ?? [];
  // Keep all metadata for existing nodes, configuration and connections.
  const libraryBlocks = blocks.filter((b) => b.library_visible !== false);
  return { state, placed, edges, catalog, blocks, libraryBlocks };
}
type Graph = ReturnType<typeof useGraphCanvas>;
function CanvasFeedback({ graph }: { graph: Graph }) {
  const { catalog, state } = graph;
  return (
    <>
      {catalog.isPending && (
        <Typography role="status">Loading block library…</Typography>
      )}
      {catalog.isError && (
        <Alert
          severity="error"
          action={
            <Button onClick={() => void catalog.refetch()}>
              Retry library
            </Button>
          }
        >
          {catalog.error.message}
        </Alert>
      )}
      {state.error && <Alert severity="warning">{state.error}</Alert>}
    </>
  );
}
function useCanvasDrop({ graph }: { graph: Graph }) {
  const { state, libraryBlocks } = graph;
  const { screenToFlowPosition } = useReactFlow();
  function onDrop(e: React.DragEvent) {
    e.preventDefault();
    try {
      const key: unknown = JSON.parse(
        e.dataTransfer.getData("application/x-pipeline-block"),
      );
      const block =
        Array.isArray(key) &&
        libraryBlocks.find(
          (b) => b.block_id === key[0] && b.version === key[1],
        );
      if (block)
        state.addBlock(
          block,
          screenToFlowPosition({ x: e.clientX, y: e.clientY }),
        );
    } catch {
      /* Foreign drag data does not alter the draft. */
    }
  }
  return onDrop;
}
function GraphSurface({ graph }: { graph: Graph }) {
  const { state, edges, blocks } = graph;
  const onDrop = useCanvasDrop({ graph });
  return (
    <Box
      aria-label="Pipeline canvas"
      sx={{
        height: 560,
        flex: { xs: "0 0 auto", md: 1 },
        minWidth: 0,
        border: "1px solid",
        borderColor: "divider",
      }}
      onDragOver={(e) => {
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
      }}
      onDrop={onDrop}
    >
      <ReactFlow<BlockNode>
        nodes={state.nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodesChange={state.changeNodes}
        onEdgesChange={state.changeEdges}
        onConnect={(c) => state.connect(c, blocks)}
        onNodeClick={(_, n) => state.selectNode(n.id)}
        onPaneClick={() => state.selectNode(null)}
        deleteKeyCode={["Backspace", "Delete"]}
        minZoom={0.1}
        fitView
        fitViewOptions={{ maxZoom: 1 }}
      >
        <Background />
        <Controls />
      </ReactFlow>
    </Box>
  );
}
function CanvasHelp() {
  const state = useEditorStore();
  return (
    <>
      <Button
        onClick={state.deleteSelected}
        disabled={!state.selectedNodeId && !state.edges.some((e) => e.selected)}
      >
        Delete selected
      </Button>
      <Typography variant="body2">
        Drag a block or use Add. Select nodes to move them with arrow keys;
        press Delete to remove nodes or connections. Connect an output handle to
        a compatible input.
      </Typography>
    </>
  );
}
function GraphCanvas({ diagnostics }: { diagnostics: Diagnostic[] }) {
  const graph = useGraphCanvas(diagnostics);
  return (
    <Stack spacing={2}>
      <CanvasFeedback graph={graph} />
      <Stack direction={{ xs: "column", md: "row" }} spacing={2}>
        <BlockLibrary
          libraryBlocks={graph.libraryBlocks}
          loaded={graph.catalog.isSuccess}
        />
        <Catalog value={graph.blocks}>
          <NodeProblems value={graph.placed.byNode}>
            <GraphSurface graph={graph} />
          </NodeProblems>
        </Catalog>
      </Stack>
      <CanvasHelp />
    </Stack>
  );
}
export function Canvas({
  diagnostics = [],
  staleDiagnostics = false,
}: {
  diagnostics?: Diagnostic[];
  staleDiagnostics?: boolean;
}) {
  return (
    <ReactFlowProvider>
      <StaleDiagnostics value={staleDiagnostics}>
        <GraphCanvas diagnostics={diagnostics} />
      </StaleDiagnostics>
    </ReactFlowProvider>
  );
}

// AI contribution: 50% or more AI-generated
import { useContext } from "react";
import { Box, Paper, Typography } from "@mui/material";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import type { BlockMetadata } from "../api/blocks";
import type { Diagnostic } from "../api/validation";
import type { BlockNode } from "../state/graph";
import { Catalog, NodeProblems, StaleDiagnostics } from "./context";
interface DiagnosticProps {
  block: BlockMetadata | undefined;
  problems: Diagnostic[];
  problemColor: string;
}
function BlockPorts({ block, problems, problemColor }: DiagnosticProps) {
  return (
    <>
      {(["inputs", "outputs"] as const).map((direction) => (
        <Box key={direction}>
          {block?.[direction].map((port) => (
            <Box
              key={port.name}
              sx={{
                position: "relative",
                py: 0.5,
                textAlign: direction === "inputs" ? "left" : "right",
              }}
            >
              <Handle
                id={port.name}
                type={direction === "inputs" ? "target" : "source"}
                position={
                  direction === "inputs" ? Position.Left : Position.Right
                }
                aria-label={`${direction} ${port.name}`}
              />
              <Typography
                variant="caption"
                color={
                  direction === "inputs" &&
                  problems.some((p) => p.port === port.name)
                    ? problemColor
                    : undefined
                }
              >
                {port.name} ({port.kind})
              </Typography>
            </Box>
          ))}
        </Box>
      ))}
    </>
  );
}
function BlockProblems({
  block,
  blockId,
  problems,
  stale,
  problemColor,
}: DiagnosticProps & { blockId: string; stale: boolean }) {
  return (
    <>
      {problems.length > 0 && (
        <Box
          component="ul"
          aria-label={`${stale ? "Previous problems" : "Problems"} in ${block?.name ?? blockId}`}
          sx={{ m: 0, mt: 1, pl: 2 }}
        >
          {problems.map((p, index) => (
            <Typography
              key={index}
              component="li"
              variant="caption"
              color={problemColor}
              sx={{ display: "list-item" }}
            >
              {p.message}
            </Typography>
          ))}
        </Box>
      )}
    </>
  );
}
export function BlockCard({ id, data, selected }: NodeProps<BlockNode>) {
  const block = useContext(Catalog).find(
    (b) => b.block_id === data.block_id && b.version === data.block_version,
  );
  const problems = useContext(NodeProblems).get(id) ?? [];
  const stale = useContext(StaleDiagnostics);
  const problemColor = stale ? "text.secondary" : "error.main";
  return (
    <Paper
      variant="outlined"
      aria-invalid={!stale && problems.length > 0}
      sx={{
        p: 2,
        minWidth: 210,
        maxWidth: 280,
        borderColor: problems.length
          ? problemColor
          : selected
            ? "primary.main"
            : "divider",
        borderWidth: selected || problems.length ? 2 : 1,
      }}
    >
      <Typography sx={{ fontWeight: "bold" }}>
        {block?.name ?? data.block_id}
      </Typography>
      <Typography variant="caption">
        {block?.category ?? "Unavailable block"} · v{data.block_version}
      </Typography>
      <BlockPorts
        block={block}
        problems={problems}
        problemColor={problemColor}
      />
      <BlockProblems
        block={block}
        blockId={data.block_id}
        problems={problems}
        stale={stale}
        problemColor={problemColor}
      />
    </Paper>
  );
}

// AI contribution: 50% or more AI-generated
import { useState } from "react";
import { Box, Button, Paper, TextField, Typography } from "@mui/material";
import type { BlockMetadata } from "../api/blocks";
import { useEditorStore } from "../state/editor";

function LibraryBlock({ b }: { b: BlockMetadata }) {
  const addBlock = useEditorStore((state) => state.addBlock);
  return (
    <Box
      draggable
      onDragStart={(e) => {
        e.dataTransfer.setData(
          "application/x-pipeline-block",
          JSON.stringify([b.block_id, b.version]),
        );
        e.dataTransfer.effectAllowed = "copy";
      }}
      sx={{ mb: 2 }}
    >
      <Typography sx={{ fontWeight: "bold" }}>{b.name}</Typography>
      <Typography variant="body2">
        {b.category} · v{b.version}
      </Typography>
      <Typography variant="caption" component="p">
        Inputs:{" "}
        {b.inputs.map((p) => `${p.name} (${p.kind})`).join(", ") || "none"}
      </Typography>
      <Typography variant="caption" component="p">
        Outputs:{" "}
        {b.outputs.map((p) => `${p.name} (${p.kind})`).join(", ") || "none"}
      </Typography>
      <Button onClick={() => addBlock(b)}>Add {b.name}</Button>
    </Box>
  );
}
export function BlockLibrary({
  libraryBlocks,
  loaded,
}: {
  libraryBlocks: BlockMetadata[];
  loaded: boolean;
}) {
  const [search, setSearch] = useState("");
  return (
    <Paper
      component="aside"
      variant="outlined"
      sx={{
        p: 2,
        width: { md: 280 },
        flexShrink: 0,
        maxHeight: { xs: 360, md: 560 },
        overflowY: "auto",
      }}
    >
      <Typography component="h2" variant="h2">
        Block library
      </Typography>
      <TextField
        label="Search blocks"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        fullWidth
        sx={{ my: 2 }}
      />
      {loaded && !libraryBlocks.length && (
        <Typography>No blocks are available to add.</Typography>
      )}

      {libraryBlocks
        .filter((b) =>
          `${b.name} ${b.category} ${b.block_id}`
            .toLowerCase()
            .includes(search.toLowerCase()),
        )
        .map((b) => (
          <LibraryBlock key={`${b.block_id}@${b.version}`} b={b} />
        ))}
    </Paper>
  );
}

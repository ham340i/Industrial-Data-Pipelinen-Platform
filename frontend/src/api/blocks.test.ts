// AI contribution: 50% or more AI-generated
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";
import { getBlocks } from "./blocks";
import { rowCountBlock, sampleBlock } from "../test/blocks";
import { server } from "../test/server";

const url = "http://127.0.0.1:8000/api/v1/blocks";

it("keeps hidden metadata available and accepts older catalogs without visibility", async () => {
  const legacy = { ...rowCountBlock };
  delete legacy.library_visible;
  server.use(
    http.get(url, () =>
      HttpResponse.json([sampleBlock, rowCountBlock, legacy]),
    ),
  );
  expect(await getBlocks()).toEqual([sampleBlock, rowCountBlock, legacy]);
});

it.each(["false", 0, null])(
  "rejects malformed library visibility %j",
  async (value) => {
    server.use(
      http.get(url, () =>
        HttpResponse.json([{ ...sampleBlock, library_visible: value }]),
      ),
    );
    await expect(getBlocks()).rejects.toMatchObject({
      kind: "invalid-response",
    });
  },
);

it("accepts preview capability for the audited rules block and rejects other quality metadata", async () => {
  const quality = {
    ...rowCountBlock,
    block_id: "quality.rules",
    block_type: "quality",
    version: "1.0.0",
    supports_preview: true,
    preview_reason: null,
  };
  server.use(http.get(url, () => HttpResponse.json([quality])));
  expect(await getBlocks()).toEqual([quality]);
  server.use(
    http.get(url, () =>
      HttpResponse.json([{ ...quality, block_id: "quality.row_count" }]),
    ),
  );
  await expect(getBlocks()).rejects.toMatchObject({ kind: "invalid-response" });
});

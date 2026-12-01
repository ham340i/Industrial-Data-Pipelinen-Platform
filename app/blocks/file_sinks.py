# AI contribution: 50% or more AI-generated
"""Atomic, no-clobber-by-default file writers (#20).

Split from app/blocks/files.py so readers and writers stay separately
reviewable. Targets are confined to the workspace by the same
resource_path rule the readers use.
"""

from __future__ import annotations

import logging
import os
from abc import abstractmethod
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import Field

from app.blocks.base import Block
from app.blocks.context import BlockContext
from app.blocks.contracts import (
    BlockDescriptor,
    Column,
    DataSchema,
    Port,
    PortValues,
    Table,
)
from app.blocks.errors import BlockError
from app.blocks.frames import Frame, FrameValues
from app.blocks.files import ResourceConfig, resource_path
from app.blocks.tabular import TABLE_PORT, descriptor_values, to_frame

ARROW_TYPES = {
    "string": pa.string(),
    "integer": pa.int64(),
    "number": pa.float64(),
    "boolean": pa.bool_(),
}


logger = logging.getLogger(__name__)


class SinkConfig(ResourceConfig):
    overwrite: Literal["error", "replace"] = "error"
    null_value: str = Field(default="NULL", min_length=1, max_length=64)


ARTIFACT_SCHEMA = DataSchema(
    columns=(
        Column(name="location", dtype="string"),
        Column(name="format", dtype="string"),
        Column(name="row_count", dtype="integer"),
        Column(name="schema_json", dtype="string"),
    )
)
ARTIFACT_PORT = Port(name="artifact", data_schema=ARTIFACT_SCHEMA)


class FileSink(Block[SinkConfig]):
    config_model = SinkConfig
    suffix = ""

    frame_native = True

    @abstractmethod
    def _write(self, path: Path, frame: Frame, config: SinkConfig) -> None:
        """Serialize ``frame`` to the temporary ``path``; each format implements it."""

    def _artifact(self, config: SinkConfig, frame: Frame) -> Table:
        return Table(
            data_schema=ARTIFACT_SCHEMA,
            rows=(
                {
                    "location": config.resource_ref,
                    "format": self.suffix[1:],
                    "row_count": frame.data.height,
                    "schema_json": frame.data_schema.model_dump_json(),
                },
            ),
        )

    @staticmethod
    def _temporary_beside(target: Path) -> Path:
        with NamedTemporaryFile(
            dir=target.parent, prefix=".lps-", suffix=".tmp", delete=False
        ) as stream:
            return Path(stream.name)

    def _write_flushed(
        self, temporary: Path, frame: Frame, config: SinkConfig, context: BlockContext
    ) -> None:
        self._write(temporary, frame, config)
        context.check_cancelled()
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())

    @staticmethod
    def _discard(temporary: Path, context: BlockContext) -> None:
        try:
            temporary.unlink(missing_ok=True)
        except OSError as exc:
            # Publication is already final after link/replace. A
            # cleanup-only failure cannot revoke it or mask a primary
            # failure. Never log exception text or the private path.
            logger.warning(
                "Run %s node %s: temporary cleanup failed (%s)",
                context.run_id,
                context.node_id,
                type(exc).__name__,
            )

    def _execute(
        self, config: SinkConfig, inputs: PortValues, context: BlockContext
    ) -> PortValues:
        table = inputs["table"][0]
        assert isinstance(table, Table)
        # to_frame validates serializability before anything is published.
        frame = Frame(to_frame(table), table.data_schema)
        return {"artifact": (self._publish(config, frame, context),)}

    def _execute_frames(
        self, config: SinkConfig, inputs: FrameValues, context: BlockContext
    ) -> FrameValues:
        frame = inputs["table"][0]
        assert isinstance(frame, Frame)
        artifact = self._publish(config, frame, context)
        return {"artifact": (Frame.from_table(artifact),)}

    def _publish(
        self, config: SinkConfig, frame: Frame, context: BlockContext
    ) -> Table:
        """Write atomically and return the artifact record (#133)."""
        target = resource_path(context, config.resource_ref, self.suffix)
        artifact = self._artifact(config, frame)
        temporary: Path | None = None
        try:
            context.check_cancelled()
            if target.exists() and config.overwrite == "error":
                raise BlockError(
                    "output_exists", "Output already exists; choose replace explicitly."
                )
            # resource_path already proved target lies inside the project
            # workspace; only inputs/ is pre-created, so make output folders
            # such as outputs/ on demand instead of failing the publication.
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._temporary_beside(target)
            self._write_flushed(temporary, frame, config, context)
            context.check_cancelled()
            if config.overwrite == "replace":
                os.replace(temporary, target)
                temporary = None
            else:
                # Atomic no-clobber publication, including a destination race.
                os.link(temporary, target)
            return artifact
        except FileExistsError:
            raise BlockError(
                "output_exists", "Output already exists; choose replace explicitly."
            ) from None
        except BlockError:
            raise
        except Exception:
            raise BlockError(
                "write_failed", "Output could not be published atomically."
            ) from None
        finally:
            if temporary is not None:
                self._discard(temporary, context)


class CsvSink(FileSink):
    suffix = ".csv"
    descriptor = BlockDescriptor(
        **descriptor_values("sink.csv", "CSV Sink", "sink"),
        inputs=(TABLE_PORT,),
        outputs=(ARTIFACT_PORT,),
    )

    def _write(self, path: Path, frame: Frame, config: SinkConfig) -> None:
        if not frame.data_schema.columns:
            raise BlockError(
                "schema_required", "CSV requires at least one declared column."
            )
        strings = [c.name for c in frame.data_schema.columns if c.dtype == "string"]
        if (
            strings
            and frame.data.select(
                pl.any_horizontal(pl.col(strings) == config.null_value).any()
            ).item()
        ):
            raise BlockError(
                "ambiguous_null",
                "A string equals the CSV null marker; choose a different marker.",
                field="null_value",
            )
        frame.data.write_csv(path, null_value=config.null_value)


class ParquetSink(FileSink):
    suffix = ".parquet"
    descriptor = BlockDescriptor(
        **descriptor_values("sink.parquet", "Parquet Sink", "sink"),
        inputs=(TABLE_PORT,),
        outputs=(ARTIFACT_PORT,),
    )

    def _write(self, path: Path, frame: Frame, config: SinkConfig) -> None:
        schema = pa.schema(
            [
                pa.field(c.name, ARROW_TYPES[c.dtype], nullable=c.nullable)
                for c in frame.data_schema.columns
            ]
        )
        # Columns are already typed, so Arrow only narrows string storage.
        pq.write_table(frame.data.to_arrow().cast(schema), path)

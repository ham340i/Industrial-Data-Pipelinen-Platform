# AI contribution: 50% or more AI-generated
"""SDK adapter for the bounded PostgreSQL source (#123)."""

from app.blocks.base import Block
from app.blocks.context import BlockContext
from app.blocks.contracts import (
    BlockDescriptor,
    PortValues,
    PreviewLimits,
    PreviewObservation,
)
from app.blocks.tabular import TABLE_PORT, descriptor_values
from app.sources.postgres import PostgresSourceConfig, read_postgres


class PostgresSource(Block[PostgresSourceConfig]):
    config_model = PostgresSourceConfig
    descriptor = BlockDescriptor(
        **descriptor_values("source.postgres", "PostgreSQL Source", "source"),
        outputs=(TABLE_PORT,),
        supports_preview=True,
        preview_reason=None,
    )

    def _execute(
        self, config: PostgresSourceConfig, inputs: PortValues, context: BlockContext
    ) -> PortValues:
        return {"table": (read_postgres(config, context).table,)}

    def _preview(
        self,
        config: PostgresSourceConfig,
        inputs: PortValues,
        context: BlockContext,
        limits: PreviewLimits,
    ) -> PortValues:
        result = read_postgres(config, context, limits)
        if context.observe_preview is not None:
            context.observe_preview(
                PreviewObservation(
                    inspected_rows=result.inspected_rows,
                    full_row_count=None if result.truncated else len(result.table.rows),
                    truncated=result.truncated,
                    schema_scope="header",
                    full_count_scope="unknown" if result.truncated else "observed",
                    read_bytes=result.read_bytes,
                )
            )
        return {"table": (result.table,)}

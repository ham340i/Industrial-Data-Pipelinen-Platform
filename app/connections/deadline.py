# AI contribution: 50% or more AI-generated
"""Bound the driver's own waits without a cancellation round trip (#135)."""

from time import monotonic
from typing import TypeVar

import psycopg
from psycopg.abc import PQGen

Result = TypeVar("Result")


class ProbeConnection(psycopg.Connection[tuple[object, ...]]):
    query_deadline: float | None = None

    def wait(
        self,
        gen: PQGen[Result],
        interval: float = 0.1,
        timeout: float | None = None,
    ) -> Result:
        if self.query_deadline is not None:
            remaining = max(0.0, self.query_deadline - monotonic())
            timeout = remaining if timeout is None else min(timeout, remaining)
        try:
            return super().wait(gen, interval=interval, timeout=timeout)
        except psycopg.errors._WaitTimeout:
            # The locked driver requires callers to convert this internal
            # timeout. Close on this worker: no server cancellation or retry,
            # timer, shared socket handle, or cross-thread lock acquisition.
            self.close()
            raise TimeoutError("PostgreSQL query deadline expired") from None

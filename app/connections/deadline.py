# AI contribution: 50% or more AI-generated
"""Interrupt a silent PostgreSQL session without reusing its descriptor (#135)."""

from collections.abc import Iterator
from contextlib import contextmanager
from socket import SHUT_RDWR, socket
from threading import Event, Timer
from time import monotonic


def _duplicate_socket(fileno: int) -> socket:
    borrowed = socket(fileno=fileno)
    try:
        return borrowed.dup()
    finally:
        # The original descriptor always remains owned by psycopg/libpq.
        borrowed.detach()


def _interrupt(peer: socket, expired: Event) -> None:
    expired.set()
    try:
        peer.shutdown(SHUT_RDWR)
    except OSError:
        # The peer may already have closed; the deadline outcome still applies.
        return


@contextmanager
def probe_deadline(fileno: int, seconds: float) -> Iterator[None]:
    """Bound post-login I/O, joining the timer before descriptor cleanup.

    Shutdown wakes a blocked libpq read independently of server cooperation.
    The duplicate refers to the same socket even if the driver closes its FD.
    BaseException cancellation is preserved; ordinary errors after expiration
    become a timeout without publishing the private driver diagnostic.
    """
    peer = _duplicate_socket(fileno)
    expired = Event()
    deadline = monotonic() + seconds
    timer = Timer(seconds, _interrupt, args=(peer, expired))
    timer.daemon = True
    failure: Exception | None = None
    try:
        timer.start()
        try:
            yield
        except Exception as exc:
            failure = exc
    finally:
        timer.cancel()
        if timer.ident is not None:
            timer.join()
        peer.close()
    if expired.is_set() or monotonic() >= deadline:
        raise TimeoutError("PostgreSQL query deadline expired") from None
    if failure is not None:
        raise failure

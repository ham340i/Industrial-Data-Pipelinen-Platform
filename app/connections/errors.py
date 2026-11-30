# AI contribution: 50% or more AI-generated
"""Classify private diagnostics into fixed public outcomes (#135)."""

import psycopg


class ConnectionTestError(Exception):
    def __init__(self, code: str, message: str, status: int = 502) -> None:
        super().__init__(code)
        self.code, self.message, self.status = code, message, status


def classify_failure(exc: Exception) -> ConnectionTestError:
    state = exc.sqlstate if isinstance(exc, psycopg.Error) else None
    if state and state.startswith("28"):
        return _auth_failure()
    if state == "3D000":
        return _database_failure()
    if (
        isinstance(exc, (psycopg.errors.ConnectionTimeout, TimeoutError))
        or state == "57014"
    ):
        return _timeout_failure()
    if not isinstance(exc, (psycopg.OperationalError, OSError)):
        return ConnectionTestError(
            "postgres_connection_error",
            "Connection test could not complete. Try again.",
            503,
        )
    return _diagnostic_failure(str(exc).casefold())


def _diagnostic_failure(text: str) -> ConnectionTestError:
    # Inspect locally only: this text may contain credentials and machine paths.
    if "timeout" in text or "timed out" in text:
        return _timeout_failure()
    if any(
        phrase in text
        for phrase in ("authentication failed", "no password supplied", "pg_hba.conf")
    ):
        return _auth_failure()
    if any(
        phrase in text
        for phrase in (
            "ssl error",
            "ssl connection",
            "ssl negotiation",
            "sslmode",
            "does not support ssl",
            "root certificate",
            "certificate verify",
            "certificate verification",
            "tls handshake",
            "tls connection",
        )
    ):
        return ConnectionTestError(
            "postgres_tls_error",
            "TLS negotiation failed. Check SSL mode and the API's trusted CA setup.",
        )
    if "database" in text and "does not exist" in text:
        return _database_failure()
    return ConnectionTestError(
        "postgres_network_error",
        "Could not reach PostgreSQL. Check the host, port and network access.",
    )


def _timeout_failure() -> ConnectionTestError:
    return ConnectionTestError(
        "postgres_timeout", "Connection test timed out. Check the host and port.", 504
    )


def _auth_failure() -> ConnectionTestError:
    return ConnectionTestError(
        "postgres_auth_failed",
        "Authentication failed. Check the user, secret and server access rules.",
    )


def _database_failure() -> ConnectionTestError:
    return ConnectionTestError(
        "postgres_configuration_error", "Database was not found. Check its name."
    )

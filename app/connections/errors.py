# AI contribution: 50% or more AI-generated
"""Classify private diagnostics into fixed public outcomes (#135)."""

import re

import psycopg

_QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
_AUTH_PHRASES = (
    "authentication failed",
    "no password supplied",
    "no pg_hba.conf entry",
    "authentication method requirement",
    "server requested a cleartext password",
    "server requested md5 authentication",
    "server did not complete authentication",
)
_TIMEOUT_PHRASES = (
    "connection timed out",
    "timeout expired",
    "timeout while connecting",
    "canceling statement due to statement timeout",
)
_TLS_PHRASES = (
    "ssl error",
    "ssl connection",
    "ssl negotiation",
    "invalid sslmode value",
    "does not support ssl",
    "root certificate",
    "certificate verify",
    "certificate verification",
    "tls handshake",
    "tls connection",
)
_UNAVAILABLE_PHRASES = (
    "too many clients already",
    "remaining connection slots are reserved",
    "database system is starting up",
    "database system is shutting down",
    "database system is in recovery mode",
    "cannot connect now",
)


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
    if state and (state.startswith("53") or state in {"57P01", "57P02", "57P03"}):
        return _unavailable_failure()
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
    # Connection-time errors often lack SQLSTATE. Never match identifier words.
    text = _QUOTED.sub("[quoted]", text)
    if any(phrase in text for phrase in _AUTH_PHRASES):
        return _auth_failure()
    if re.search(r"\bdatabase\s+\[quoted\]\s+does not exist\b", text):
        return _database_failure()
    if any(phrase in text for phrase in _UNAVAILABLE_PHRASES):
        return _unavailable_failure()
    if any(phrase in text for phrase in _TIMEOUT_PHRASES):
        return _timeout_failure()
    if any(phrase in text for phrase in _TLS_PHRASES):
        return ConnectionTestError(
            "postgres_tls_error",
            "TLS negotiation failed. Check SSL mode and the API's trusted CA setup.",
        )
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


def _unavailable_failure() -> ConnectionTestError:
    return ConnectionTestError(
        "postgres_unavailable",
        "PostgreSQL is not accepting connections. Wait for server capacity "
        "or startup to finish, then retry.",
        503,
    )

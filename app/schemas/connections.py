# AI contribution: 50% or more AI-generated
"""Public connection settings contain a reference, never a password (#135)."""

import re
from ipaddress import ip_address
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PostgresConnectionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    host: str = Field(min_length=1, max_length=253)
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=63, pattern=r"^[\w.$-]+$")
    user: str = Field(min_length=1, max_length=63, pattern=r"^[\w.$-]+$")
    secret_ref: str = Field(
        min_length=16,
        max_length=80,
        pattern=r"^env:LPS_SECRET_[A-Z][A-Z0-9_]{0,63}$",
    )
    sslmode: Literal["disable", "require", "verify-ca", "verify-full"] = "verify-full"

    @field_validator("host")
    @classmethod
    def single_tcp_host(cls, value: str) -> str:
        try:
            ip_address(value)
            if "%" in value:
                raise ValueError("Scoped IP addresses are not supported")
            return value
        except ValueError:
            labels = value.rstrip(".").split(".")
            if not all(
                re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                for label in labels
            ):
                raise ValueError(
                    "Use one DNS hostname or unscoped IP address"
                ) from None
            return value


class ConnectionTestResult(BaseModel):
    status: Literal["ok"] = "ok"
    message: str = "PostgreSQL connection succeeded."

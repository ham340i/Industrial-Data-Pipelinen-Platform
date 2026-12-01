# AI contribution: 50% or more AI-generated
"""Schedule request and response contracts (#152)."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.schedules.cron import MAX_LENGTH

MissedRunPolicy = Literal["skip", "run_once"]
CronText = Annotated[str, Field(min_length=1, max_length=MAX_LENGTH)]
StoredPolicy = Annotated[
    MissedRunPolicy,
    Field(
        description="What to do about a run missed while the API was stopped. "
        "Stored only: nothing acts on it until background scheduling (#129)."
    ),
]
ZoneName = Annotated[str, Field(min_length=1, max_length=64)]


class ScheduleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cron_expression: CronText
    time_zone: ZoneName
    enabled: StrictBool = True
    missed_run_policy: StoredPolicy = "skip"


class ScheduleUpdate(BaseModel):
    """Only the supplied fields change; null is refused rather than ignored."""

    model_config = ConfigDict(extra="forbid")
    # Defaults are never applied: callers read the supplied fields only.
    cron_expression: CronText = "* * * * *"
    time_zone: ZoneName = "UTC"
    enabled: StrictBool = True
    missed_run_policy: StoredPolicy = "skip"

    @model_validator(mode="after")
    def changes_something(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Supply at least one field to change.")
        return self


class ScheduleResponse(BaseModel):
    id: str
    pipeline_id: str
    cron_expression: str
    time_zone: str
    enabled: bool
    missed_run_policy: StoredPolicy
    created_at: datetime
    updated_at: datetime
    # The same instant twice; both None while the schedule is disabled.
    next_run_at: datetime | None
    next_run_local: datetime | None
    # timing_unavailable: stored timing cannot be read, e.g. a zone this host
    # lacks. never_runs: it can be read but no future date matches.
    problem: Literal["timing_unavailable", "never_runs"] | None


class SchedulePage(BaseModel):
    items: list[ScheduleResponse]
    total: int
    offset: int
    limit: int

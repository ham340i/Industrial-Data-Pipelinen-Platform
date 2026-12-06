# AI contribution: 50% or more AI-generated
"""Create, list, read, update and disable a pipeline's schedules (#152).

Nothing here starts a run: the background runner (#129) does, and is woken
after each change. The next run time is calculated for each response instead
of being stored, so it is never stale.
"""

from datetime import UTC, datetime
import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.metadata.database import Database
from app.metadata.models import Schedule, utc_now
from app.pipelines.api import PipelineError, latest_revision
from app.projects import database
from app.schedules.cron import CronError, parse_cron
from app.schedules.next_run import UnknownTimeZone, next_run, time_zone
from app.schedules.runner import ScheduleRunner, schedule_runner
from app.schemas.schedules import (
    MissedRunPolicy,
    ScheduleCreate,
    SchedulePage,
    ScheduleResponse,
    ScheduleUpdate,
)

logger = logging.getLogger(__name__)
TIMING = {"cron_expression", "time_zone"}
router = APIRouter(
    prefix="/api/v1/projects/{project_id}/pipelines/{pipeline_id}/schedules",
    tags=["schedules"],
)


def clock() -> datetime:
    """Current UTC time; replaced in tests to pin daylight-saving dates."""
    return datetime.now(UTC)


Db = Annotated[Database, Depends(database)]
Now = Annotated[datetime, Depends(clock)]
Runner = Annotated[ScheduleRunner | None, Depends(schedule_runner)]


def checked_timing(expression: str, zone_name: str, now: datetime) -> str:
    """Refuse timing that cannot run; return the normalized expression."""
    try:
        cron = parse_cron(expression)
    except CronError as exc:
        raise PipelineError(
            "invalid_cron_expression", f"The cron expression is invalid. {exc}", 422
        ) from None
    try:
        zone = time_zone(zone_name)
    except UnknownTimeZone:
        raise PipelineError(
            "unknown_time_zone",
            "The time zone is not recognized. Use an IANA name such as "
            "America/Toronto or UTC.",
            422,
        ) from None
    if next_run(cron, zone, now) is None:
        raise PipelineError(
            "cron_never_runs",
            "The cron expression never matches a calendar date. "
            "Check the day of month and month.",
            422,
        )
    return cron.text


def describe(schedule: Schedule, now: datetime) -> ScheduleResponse:
    due = local = problem = None
    if schedule.enabled:
        try:
            zone = time_zone(schedule.time_zone)
            due = next_run(parse_cron(schedule.cron_expression), zone, now)
            local = due.astimezone(zone) if due else None
            if due is None:
                logger.warning("Schedule %s never runs", schedule.id)
                problem = "never_runs"
        except (CronError, UnknownTimeZone):
            # Time zone data differs between hosts; keep the list usable.
            logger.warning("Schedule %s timing cannot be read", schedule.id)
            problem = "timing_unavailable"
    return ScheduleResponse.model_validate(
        {
            "id": schedule.id,
            "pipeline_id": schedule.pipeline_id,
            "cron_expression": schedule.cron_expression,
            "time_zone": schedule.time_zone,
            "enabled": schedule.enabled,
            "missed_run_policy": schedule.missed_run_policy,
            "created_at": schedule.created_at.replace(tzinfo=UTC),
            "updated_at": schedule.updated_at.replace(tzinfo=UTC),
            "next_run_at": due,
            "next_run_local": local,
            "problem": problem,
        }
    )


def owned(session: Session, pipeline_id: UUID, schedule_id: UUID) -> Schedule:
    schedule = session.get(Schedule, str(schedule_id))
    if schedule is None or schedule.pipeline_id != str(pipeline_id):
        raise PipelineError("schedule_not_found", "Schedule was not found.", 404)
    return schedule


def conflict() -> PipelineError:
    return PipelineError(
        "schedule_conflict",
        "This pipeline already has a schedule with the same timing and time zone.",
    )


def refuse_same_timing(session: Session, schedule: Schedule) -> None:
    """The unique constraint compares text; this compares meaning.

    Callers hold SQLite's single write lock, so no other request can add an
    equivalent schedule between this check and the commit.
    """
    wanted = parse_cron(schedule.cron_expression).timing
    others = session.scalars(
        select(Schedule).where(
            Schedule.pipeline_id == schedule.pipeline_id,
            Schedule.time_zone == schedule.time_zone,
            Schedule.id != schedule.id,
        )
    )
    for other in others:
        try:
            same = parse_cron(other.cron_expression).timing == wanted
        except CronError:
            logger.warning("Schedule %s timing cannot be read", other.id)
            continue
        if same:
            raise conflict()


@router.post("", response_model=ScheduleResponse, status_code=201)
def create_schedule(
    project_id: UUID,
    pipeline_id: UUID,
    payload: ScheduleCreate,
    db: Db,
    now: Now,
    runner: Runner,
) -> ScheduleResponse:
    try:
        with db.transaction(write=True) as session:
            latest_revision(session, project_id, pipeline_id, db)
            schedule = Schedule(
                pipeline_id=str(pipeline_id),
                cron_expression=checked_timing(
                    payload.cron_expression, payload.time_zone, now
                ),
                time_zone=payload.time_zone,
                enabled=payload.enabled,
                missed_run_policy=payload.missed_run_policy,
            )
            session.add(schedule)
            session.flush()
            refuse_same_timing(session, schedule)
            result = describe(schedule, now)
    except IntegrityError:
        raise conflict() from None
    logger.info("Schedule %s created for pipeline %s", result.id, pipeline_id)
    if runner is not None:
        runner.wake()
    return result


@router.get("", response_model=SchedulePage)
def list_schedules(
    project_id: UUID,
    pipeline_id: UUID,
    db: Db,
    now: Now,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> SchedulePage:
    with db.transaction() as session:
        latest_revision(session, project_id, pipeline_id, db)
        mine = Schedule.pipeline_id == str(pipeline_id)
        total = session.scalar(select(func.count()).select_from(Schedule).where(mine))
        rows = session.scalars(
            select(Schedule)
            .where(mine)
            .order_by(Schedule.created_at, Schedule.id)
            .offset(offset)
            .limit(limit)
        )
        items = [describe(schedule, now) for schedule in rows]
    return SchedulePage(items=items, total=total or 0, offset=offset, limit=limit)


@router.get("/{schedule_id}", response_model=ScheduleResponse)
def get_schedule(
    project_id: UUID, pipeline_id: UUID, schedule_id: UUID, db: Db, now: Now
) -> ScheduleResponse:
    with db.transaction() as session:
        latest_revision(session, project_id, pipeline_id, db)
        return describe(owned(session, pipeline_id, schedule_id), now)


@router.patch("/{schedule_id}", response_model=ScheduleResponse)
def update_schedule(
    project_id: UUID,
    pipeline_id: UUID,
    schedule_id: UUID,
    payload: ScheduleUpdate,
    db: Db,
    now: Now,
    runner: Runner,
) -> ScheduleResponse:
    """Change the supplied fields; ``enabled: false`` disables the schedule."""
    changes = payload.model_dump(exclude_unset=True)
    try:
        with db.transaction(write=True) as session:
            latest_revision(session, project_id, pipeline_id, db)
            schedule = owned(session, pipeline_id, schedule_id)
            apply_changes(schedule, changes, now)
            session.flush()
            if TIMING & changes.keys():
                refuse_same_timing(session, schedule)
            result = describe(schedule, now)
    except IntegrityError:
        raise conflict() from None
    logger.info("Schedule %s updated: %s", schedule_id, ", ".join(sorted(changes)))
    if runner is not None:
        runner.wake()
    return result


def apply_changes(
    schedule: Schedule, changes: dict[str, str | bool | MissedRunPolicy], now: datetime
) -> None:
    expression = str(changes.get("cron_expression", schedule.cron_expression))
    zone_name = str(changes.get("time_zone", schedule.time_zone))
    # Disabling must work even when stored timing can no longer be read.
    turning_on = changes.get("enabled") is True
    if turning_on or TIMING & changes.keys():
        expression = checked_timing(expression, zone_name, now)
    wanted = {**changes, "cron_expression": expression}
    if any(getattr(schedule, name) != value for name, value in wanted.items()):
        for name, value in wanted.items():
            setattr(schedule, name, value)
        schedule.updated_at = utc_now()

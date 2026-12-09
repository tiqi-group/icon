import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, NamedTuple

import pytz
import sqlalchemy.orm
from sqlalchemy import Row, Select, select, update
from sqlalchemy.exc import NoResultFound

from icon.server.data_access.models.enums import JobRunStatus
from icon.server.data_access.models.sqlite.experiment_source import ExperimentSource
from icon.server.data_access.models.sqlite.job import Job
from icon.server.data_access.models.sqlite.job_run import JobRun

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from icon.server.web_server.socketio_emit_queue import EmitQueue


logger = logging.getLogger(__name__)


class ScheduledRun(NamedTuple):
    """What a run's result file is named after."""

    scheduled_time: datetime
    """Aware, in UTC when read from the database."""
    experiment_id: str


def scheduled_time_to_utc(
    scheduled_time: datetime, timezone: pytz.BaseTzInfo
) -> datetime:
    """Return `scheduled_time` as an aware time in UTC.

    SQLite keeps no time zone, so a scheduled time read back from it is the
    naive wall-clock time in `timezone` that it was created in. An aware time
    is only converted.

    Args:
        scheduled_time: The scheduled time as stored or already aware.
        timezone: Time zone the naive wall-clock time was created in.
    """
    if scheduled_time.tzinfo is None:
        scheduled_time = timezone.localize(scheduled_time)
    return scheduled_time.astimezone(UTC)


def _select_scheduled_runs() -> Select[tuple[datetime, str]]:
    return (
        select(JobRun.scheduled_time, ExperimentSource.experiment_id)
        .join(JobRun.job)
        .join(Job.experiment_source)
    )


def _scheduled_run(
    row: Row[tuple[datetime, str]], timezone: pytz.BaseTzInfo
) -> ScheduledRun:
    scheduled_time, experiment_id = row
    return ScheduledRun(scheduled_time_to_utc(scheduled_time, timezone), experiment_id)


def run_cancelled_or_failed(job_run: JobRun) -> bool:
    """Check if an already fetched run was cancelled or failed.

    Args:
        job_run: The run to check.

    Returns:
        True if the run status is CANCELLED or FAILED, False otherwise.
    """
    if job_run.status in (JobRunStatus.CANCELLED, JobRunStatus.FAILED):
        logger.info(
            "JobRun with id %s %s.",
            job_run.id,
            job_run.status.value,
        )
        return True
    return False


class JobRunRepository:
    """Repository for `JobRun` entities.

    Provides methods to update and query job runs from the database. Runs are
    created by `JobTransactions.dispatch_job`.
    Emits Socket.IO events when job runs are updated.
    """

    def __init__(
        self,
        *,
        engine: "Engine",
        emit_queue: "EmitQueue",
    ) -> None:
        self.engine = engine
        self.emit_queue = emit_queue

    def update_run_by_id(
        self,
        *,
        run_id: int,
        status: JobRunStatus,
        log: str | None = None,
        only_if_status: Sequence[JobRunStatus] | None = None,
    ) -> JobRun | None:
        """Update a job run by ID and emit an update event.

        Args:
            run_id: The ID of the job run to update.
            status: New status of the run.
            log: Optional log message (e.g. failure reason).
            only_if_status: Apply the update only if current status is in the list.

        Returns:
            The updated job run, or None when the current status is non of the
            `only_if_status` statuses.
        """
        with sqlalchemy.orm.Session(self.engine) as session:
            stmt = update(JobRun).where(JobRun.id == run_id)
            if only_if_status is not None:
                stmt = stmt.where(JobRun.status.in_(only_if_status))

            run = session.execute(
                stmt.values(status=status, log=log).returning(JobRun)
            ).scalar_one_or_none()

            if run is None:
                if only_if_status is None:
                    raise NoResultFound(f"No job run with id {run_id}")
                return None

            session.commit()

            logger.debug("Updated run %s", run)

        self.emit_queue.put(
            {
                "event": "job_run.update",
                "data": {
                    "run_id": run_id,
                    "updated_properties": {
                        "status": status.value,
                        "log": log,
                    },
                },
            }
        )

        return run

    def get_runs_by_status(
        self,
        *,
        status: JobRunStatus | list[JobRunStatus],
        load_job: bool = False,
    ) -> Sequence[JobRun]:
        """Return job runs filtered by status.

        Args:
            status: Single or list of run statuses to filter on.
            load_job: If True, eagerly load the related `Job`.

        Returns:
            All matching runs.
        """
        if not isinstance(status, list):
            status = [status]

        with sqlalchemy.orm.Session(self.engine) as session:
            stmt = (
                select(JobRun)
                .where(JobRun.status.in_(status))
                .order_by(JobRun.scheduled_time.asc())
            )

            if load_job:
                stmt = stmt.options(sqlalchemy.orm.joinedload(JobRun.job))

            return session.execute(stmt).scalars().all()

    def get_run_by_job_id(self, *, job_id: int, load_job: bool = False) -> JobRun:
        """Return the run associated with a given job ID.

        Args:
            job_id: ID of the job.
            load_job: If True, eagerly load the related `Job`.

        Returns:
            The run linked to the given job.
        """
        with sqlalchemy.orm.Session(self.engine) as session:
            stmt = (
                select(JobRun)
                .where(JobRun.job_id == job_id)
                .order_by(JobRun.scheduled_time.desc())
                .limit(1)
            )

            if load_job:
                stmt = stmt.options(sqlalchemy.orm.joinedload(JobRun.job))

            run = session.execute(stmt).scalar_one()
            logger.debug("Got JobRun by job_id %s", job_id)
        return run

    def get_scheduled_run_by_job_id(
        self, *, job_id: int, timezone: pytz.BaseTzInfo
    ) -> ScheduledRun:
        """Return the scheduled time and experiment of a run by job ID.

        Args:
            job_id: ID of the job.
            timezone: Time zone the stored wall-clock time was created in.

        Returns:
            The scheduled start time (in UTC) and experiment ID of the run.
        """
        with sqlalchemy.orm.Session(self.engine) as session:
            stmt = (
                _select_scheduled_runs()
                .where(JobRun.job_id == job_id)
                .order_by(JobRun.scheduled_time.desc())
                .limit(1)
            )

            run = _scheduled_run(session.execute(stmt).one(), timezone)
            logger.debug("Got scheduled run for job_id %s", job_id)
        return run

    def get_recent_scheduled_runs(
        self, *, limit: int, timezone: pytz.BaseTzInfo
    ) -> list[ScheduledRun]:
        """Return the scheduled time (in UTC) and experiment of the most recent runs.

        Args:
            limit: Maximum number of runs to return.
            timezone: Time zone the stored wall-clock times were created in.

        Returns:
            Runs ordered from newest to oldest.
        """
        with sqlalchemy.orm.Session(self.engine) as session:
            stmt = (
                _select_scheduled_runs()
                .where(JobRun.status != JobRunStatus.PENDING)
                .order_by(JobRun.scheduled_time.desc())
                .limit(limit)
            )

            runs = [_scheduled_run(row, timezone) for row in session.execute(stmt)]
            logger.debug("Got the %s most recent scheduled runs", limit)
        return runs

    def get_scheduled_runs(self, timezone: pytz.BaseTzInfo) -> list[ScheduledRun]:
        """Return the scheduled time (in UTC) and experiment of every run.

        Args:
            timezone: Time zone the stored wall-clock times were created in.
        """
        with sqlalchemy.orm.Session(self.engine) as session:
            return [
                _scheduled_run(row, timezone)
                for row in session.execute(_select_scheduled_runs())
            ]

    def set_parameter_update_timestamp(
        self, *, run_id: int, timestamp: datetime
    ) -> None:
        """Set the paramter update timestamp.

        Args:
            run_id: ID of the job.
            timestamp: New parameter update timestamp.
        """
        with sqlalchemy.orm.Session(self.engine) as session:
            stmt = (
                update(JobRun)
                .where(JobRun.id == run_id)
                .values(parameter_update_timestamp=timestamp.astimezone(UTC))
                .returning(JobRun)
            )

            run = session.execute(stmt).scalar_one()
            session.commit()

            logger.debug("Updated parameter update timestam for run %s", run)

    def get_parameter_update_timestamp(self, *, run_id: int) -> datetime | None:
        """Get the paramter update timestamp.

        Args:
            run_id: ID of the job.

        Returns:
            The parameter update timestamp, or None if no parameter update has
            been recorded for this run yet.
        """
        with sqlalchemy.orm.Session(self.engine) as session:
            stmt = select(JobRun.parameter_update_timestamp).where(JobRun.id == run_id)

            timestamp = session.execute(stmt).scalar_one()
            logger.debug("Got parameter update timestamp for run %s", run_id)

        if timestamp is None:
            return None
        return timestamp.replace(tzinfo=UTC)

    def job_run_cancelled_or_failed(self, job_id: int) -> bool:
        """Check if a job's run was cancelled or failed.

        Args:
            job_id: ID of the job whose run should be checked.

        Returns:
            True if the run status is CANCELLED or FAILED, False otherwise.
        """
        return run_cancelled_or_failed(self.get_run_by_job_id(job_id=job_id))

    def try_update_run_by_id(
        self,
        *,
        run_id: int,
        status: JobRunStatus,
        log: str | None = None,
        only_if_status: Sequence[JobRunStatus] | None = None,
    ) -> JobRun | None:
        """Update a job run, logging any failure instead of raising.

        Args:
            run_id: ID of the job run to update.
            status: New status of the run.
            log: Optional log message (e.g. failure reason).
            only_if_status: Apply the update only while the stored status is one of
                these; see `JobRunRepository.update_run_by_id`.

        Returns:
            The updated job run, or None when the update failed or did not apply.
        """
        try:
            return self.update_run_by_id(
                run_id=run_id, status=status, log=log, only_if_status=only_if_status
            )
        except Exception:
            logger.exception(
                "Failed to update run '%s' to status '%s'", run_id, status.value
            )
            return None

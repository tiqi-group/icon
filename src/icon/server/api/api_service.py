from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING

import pydase
import requests.exceptions
import urllib3.exceptions
from pydase.task.decorator import task

from icon.server.api.configuration_controller import ConfigurationController
from icon.server.api.devices_controller import DevicesController
from icon.server.api.experiment_data_controller import ExperimentDataController
from icon.server.api.experiments_controller import ExperimentsController
from icon.server.api.parameters_controller import ParametersController
from icon.server.api.scans_controller import ScansController
from icon.server.api.scheduler_controller import SchedulerController
from icon.server.api.status_controller import StatusController

if TYPE_CHECKING:
    import multiprocessing

    from sqlalchemy.engine import Engine

    from icon.config.config import Config
    from icon.server.data_access.reconfigurable_experiment_library_client import (
        ReconfigurableExperimentLibraryClient,
    )
    from icon.server.data_access.repositories.device_repository import DeviceRepository
    from icon.server.data_access.repositories.experiment_data_repository import (
        ExperimentDataRepository,
    )
    from icon.server.data_access.repositories.job_repository import JobRepository
    from icon.server.data_access.repositories.job_run_repository import (
        JobRunRepository,
    )
    from icon.server.data_access.repositories.parameters_repository import (
        ParametersRepository,
    )
    from icon.server.hardware_processing.devices import Devices
    from icon.server.utils.types import UpdateQueue
    from icon.server.web_server.socketio_emit_queue import EmitQueue

logger = logging.getLogger(__name__)


class APIService(pydase.DataService):
    """Aggregates ICON's API controllers and manages background tasks.

    The `APIService` groups multiple controllers, each of which is a
    `pydase.DataService` exposing related API methods. It also defines
    background tasks for keeping experiment and parameter metadata
    in sync with the experiment library and InfluxDB.

    Note:
         Controllers are `pydase.DataService` instances exposed as attributes to group
         related API methods. Background tasks are implemented with
         [`pydase` tasks](https://pydase.readthedocs.io/en/latest/user-guide/Tasks/).
    """

    def __init__(
        self,
        config: Config,
        pre_processing_event_queues: list[multiprocessing.Queue[UpdateQueue]],
        experiment_library_client: ReconfigurableExperimentLibraryClient,
        devices: Devices,
        parameters_repository: ParametersRepository,
        engine: Engine,
        device_repo: DeviceRepository,
        experiment_data_repo: ExperimentDataRepository,
        job_run_repo: JobRunRepository,
        job_repo: JobRepository,
        emit_queue: EmitQueue,
    ) -> None:
        """Create a new APIService.

        Args:
        config: Configuration object.
        pre_processing_event_queues: Queues used by `ScansController` to notify
            pre-processing workers.
        experiment_library_client: Client for an experiment library
        devices: Controllers for the hardware devices
        parameters_repository: Repository for shared parameter values.
        engine: SQLAlchemy engine for the SQLite database.
        device_repo: Repository for device records.
        experiment_data_repo: Repository for HDF5 experiment data.
        job_run_repo: Repository for job run records.
        job_repo: Repository for job records.
        emit_queue: Queue for socket.io events.
        """
        super().__init__()
        self._parameters_repository = parameters_repository

        status = StatusController(
            config, devices, experiment_library_client, emit_queue
        )

        self.devices = DevicesController(config, device_repo)
        """Controller for managing external pydase-based devices."""
        self.parameters = ParametersController(
            config, parameters_repository, emit_queue
        )
        """Controller for parameter metadata and shared parameter values."""
        self.scheduler = SchedulerController(
            config,
            devices_controller=self.devices,
            parameters_controller=self.parameters,
            parameters_repository=parameters_repository,
            engine=engine,
            device_repo=device_repo,
            job_run_repo=job_run_repo,
            job_repo=job_repo,
            emit_queue=emit_queue,
        )
        """Controller to submit, inspect, and cancel scheduled jobs."""
        self.experiments = ExperimentsController(emit_queue)
        """Controller for experiment metadata."""
        self.config = ConfigurationController(
            config, on_update=status.request_refresh, emit_queue=emit_queue
        )
        """Controller for managing and updating the application's configuration."""
        self.data = ExperimentDataController(experiment_data_repo, emit_queue)
        """Controller for accessing stored experiment data."""
        self.scans = ScansController(
            pre_processing_update_queues=pre_processing_event_queues
        )
        """Controller for triggering update events for jobs across multiple worker
        processes."""
        self.status = status
        """Controller for system status monitoring."""
        self._config = config
        self._experiment_library_client = experiment_library_client

    @task(autostart=True)
    async def _update_experiment_and_parameter_metadata_task(self) -> None:
        while True:
            try:
                await self._update_experiment_and_parameter_metadata()
            except Exception:
                logger.exception(
                    "Failed to update experiment and parameter metadata: exception"
                )
            await asyncio.sleep(self._config.get().experiment_library.update_interval)

    async def _update_experiment_and_parameter_metadata(self) -> None:
        if not self._experiment_library_client.is_configured():
            logger.warning("Experiment library is not configured yet")
            return

        (
            experiment_metadata,
            parameter_metadata,
        ) = await self._experiment_library_client.load_metadata()
        self.experiments._update_experiment_metadata(
            new_experiments=experiment_metadata
        )

        hardware_dict = (
            await self._experiment_library_client.get_setup_hardware_description()
        )
        self.experiments.hardware_description = json.dumps(hardware_dict)

        await self.parameters._update_parameter_metadata_and_display_groups(
            parameter_metadata=parameter_metadata
        )
        try:
            self.parameters._create_missing_influxdb_entries()
        except (
            urllib3.exceptions.MaxRetryError,
            requests.exceptions.ConnectionError,
        ):
            logger.warning(
                "InfluxDB is not available! Please check your configuration."
            )

    @task(autostart=True)
    async def _initialise_parameters_repository_task(self) -> None:
        """Periodically attempts to initialise the ParametersRepository until successful."""
        while not self._parameters_repository.initialised:
            try:
                self._parameters_repository.initialise()
            except (
                urllib3.exceptions.MaxRetryError,
                requests.exceptions.ConnectionError,
            ):
                logger.warning(
                    "Failed to initialise ParametersRepository as InfluxDB is not "
                    "available. Retrying..."
                )

            await asyncio.sleep(5)

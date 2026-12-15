import errno
import itertools
import json
import logging
import re
import shlex
import stat
import threading
import time
import unicodedata
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypedDict, cast

import h5py  # type: ignore
import numpy as np
import numpy.typing as npt
import pytz
from sqlalchemy.exc import NoResultFound

from icon.server.data_access.experiment_data import (
    DatabaseValueType,
    ExperimentData,
    ExperimentDataPoint,
    ExperimentDeviceData,
    FitResult,
    HardwareProcessingError,
    ParameterValue,
    PlotWindowMetadata,
    ReadoutMetadata,
    Readouts,
)
from icon.server.data_access.models.sqlite.scan_parameter import (
    ScanParameter,
    contains_realtime_parameter,
)
from icon.server.data_access.repositories.job_repository import JobRepository
from icon.server.data_access.repositories.job_run_repository import (
    JobRunRepository,
    ScheduledRun,
    scheduled_time_to_utc,
)

if TYPE_CHECKING:
    from icon.config.config import Config
    from icon.server.web_server.socketio_emit_queue import EmitQueue


logger = logging.getLogger(__name__)

SCHEMA_VERSION = "1.0.0"

MOST_RECENT_JOB_RUNS = 10
"""How many of the newest job runs to search when no job is specified."""

DEFAULT_MAX_TRANSFER_BYTES = 4_000_000
"""Approximate cap on the serialised payload of one data request."""


class _Hdf5DatasetCommonParams(TypedDict):
    """Common parameters for HDF5 Datasets."""

    compression: str
    compression_opts: int


_common_hdf5_dataset_params: _Hdf5DatasetCommonParams = {
    "compression": "gzip",
    "compression_opts": 4,
}


class HDF5FileMode(StrEnum):
    """HDF5 File modes - see https://docs.h5py.org/en/stable/high/file.html#opening-creating-files."""

    READ_ONLY = "r"
    """Read-only, file must exist (default)"""
    READ_WRITE_OR_FAIL = "r+"
    """Read/write, fail if not exists"""
    READ_WRITE_OR_CREATE = "a"
    """Read/write if exists, create otherwise"""
    CREATE_OR_FAIL = "w-"
    """Create file, fail if exists"""
    CREATE_OR_TRUNCATE = "w"
    """Create file, truncate if exists"""


class OSFileLockError(OSError):
    """Raised when an HDF5 file is locked by another process."""


_H5_FILE_OPEN_POLL_INTERVAL = 0.05
"""Initial wait between attempts to open a locked HDF5 file."""

_H5_FILE_OPEN_MAX_POLL_INTERVAL = 0.5
"""Cap on the exponential backoff between HDF5 file open attempts."""

_file_locks: dict[str, threading.RLock] = {}
"""Holding one process-wide lock for each result file, forcing sequential reads per file per process."""


class ResultsDirectoryNotFoundError(FileNotFoundError):
    """Raised when the configured results directory is missing or unusable."""


class FlatResultLayoutError(RuntimeError):
    """Raised when result files still sit directly in the results directory."""


class ResultPaths:
    """Paths of the experiment data result files, rooted in the configured directory.

    The results directory, the config file location and the time zone are read
    from the config exactly once, on construction; all methods work on the
    values stored then.
    """

    def __init__(self, config: "Config", job_run_repository: JobRunRepository) -> None:
        cfg = config.get()
        self.results_dir = Path(cfg.data.results_dir).expanduser()
        self._config_path = config.path
        self._timezone = pytz.timezone(cfg.date.timezone)
        self._job_run_repository = job_run_repository

    def require(self) -> Path:
        """Return the results directory, which must exist.

        Raises:
            ResultsDirectoryNotFoundError: The directory does not exist, is not a
                directory or cannot be accessed, so no experiment data can be saved.
        """
        try:
            mode = self.results_dir.stat().st_mode
        except FileNotFoundError:
            problem = "does not exist"
        except OSError as exc:
            problem = f"cannot be accessed ({exc.strerror})"
        else:
            if stat.S_ISDIR(mode):
                return self.results_dir
            problem = "is not a directory"
        raise self._error(problem)

    def ensure(self) -> Path:
        """Return the results directory, creating it if it does not exist.

        Missing parent directories are not created, so that a path on an unmounted
        drive fails instead of filling the local disk.

        Raises:
            ResultsDirectoryNotFoundError: The directory cannot be created, is not
                a directory or cannot be accessed.
        """
        try:
            self.results_dir.mkdir()
        except FileExistsError:
            pass  # Whether it is a usable directory is checked below.
        except OSError as exc:
            raise self._error(f"cannot be created ({exc.strerror})") from exc
        else:
            logger.info(
                "Created results directory %r.", str(self.results_dir.absolute())
            )
        return self.require()

    def prepare(self) -> None:
        """Prepare the results directory for the server to start.

        Creates the directory if it does not exist. If it is unusable, only a
        warning is logged, as scans then fail with the same message.

        Raises:
            SystemExit: Result files still use the flat layout, so ICON would not
                find them.
        """
        try:
            results_dir = self.ensure()
        except ResultsDirectoryNotFoundError as exc:
            logger.warning("%s", exc)
            return
        try:
            require_day_folder_layout(results_dir, self._timezone)
        except FlatResultLayoutError as exc:
            logger.error(  # noqa: TRY400
                "%s Move them into day folders and rename them with: "
                "icon-migrate-results-dir --config %s",
                exc,
                shlex.quote(str(self._config_path)),
            )
            raise SystemExit(1) from None

    def by_job_id(self, job_id: int) -> Path:
        """Return the HDF5 file path for a job.

        Args:
            job_id: Job identifier.

        Returns:
            Path derived from the job's scheduled time and experiment (see
            `result_path`).
        """
        return self._path_for(
            self._job_run_repository.get_scheduled_run_by_job_id(
                job_id=job_id, timezone=self._timezone
            )
        )

    def recent_paths(self) -> list[Path]:
        """Return the paths of the newest result files, newest first."""
        return [
            self._path_for(run)
            for run in self._job_run_repository.get_recent_scheduled_runs(
                limit=MOST_RECENT_JOB_RUNS, timezone=self._timezone
            )
        ]

    def _path_for(self, run: ScheduledRun) -> Path:
        """Return the path of `run`'s result file under the results directory."""
        return result_path(self.results_dir, run)

    def _error(self, problem: str) -> ResultsDirectoryNotFoundError:
        return ResultsDirectoryNotFoundError(
            f"Results directory {str(self.results_dir.absolute())!r} {problem}, so no "
            "experiment data can be saved. Set 'data.results_dir' in "
            f"{str(self._config_path)!r} to a directory ICON can access."
        )


_RESULT_TIME_FORMAT = "%Y%m%dT%H%M%S.%fZ"
"""Scheduled time in UTC in result filenames, in ISO 8601 basic format.

Free of the `:` and spaces that Windows rejects. Microseconds are kept so that
runs scheduled within the same second get different files.
"""

_MAX_EXPERIMENT_NAME_LENGTH = 64
"""Longest experiment name kept in a result filename."""


def experiment_name(experiment_id: str) -> str:
    """Return the instance name of `module.Class (Instance name)`, as shown in the UI."""
    match = re.fullmatch(r"\S+ \((.+)\)", experiment_id)
    return match.group(1) if match else experiment_id


def _filename_safe(name: str) -> str:
    """Return `name` reduced to characters that are safe in filenames everywhere."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_name).strip("._-")
    return safe[:_MAX_EXPERIMENT_NAME_LENGTH].rstrip("._-")


def result_path(results_dir: Path, run: ScheduledRun) -> Path:
    """Return the path of the result file of `run`.

    Result files are grouped into one folder per UTC day and named after the
    run's scheduled time in UTC and experiment name, e.g.
    `<results_dir>/2026-03-24/20260324T235900.000000Z_Ramsey.h5`. The name
    is left out if nothing of it is filename-safe.

    Raises:
        ValueError: The scheduled time is naive, so its UTC time is unknown.
    """
    if run.scheduled_time.tzinfo is None:
        raise ValueError(
            f"Scheduled time {run.scheduled_time} has no time zone; read it "
            "through JobRunRepository or scheduled_time_to_utc."
        )
    scheduled_time = run.scheduled_time.astimezone(UTC)
    stem = f"{scheduled_time:{_RESULT_TIME_FORMAT}}"
    if name := _filename_safe(experiment_name(run.experiment_id)):
        stem = f"{stem}_{name}"
    return results_dir / f"{scheduled_time:%Y-%m-%d}" / f"{stem}.h5"


def _flat_result_filename(scheduled_time: datetime) -> str:
    """Return the filename used before day folders, e.g. `2026-03-24 23:59:00.h5`."""
    return f"{scheduled_time}.h5"


def find_flat_result_files(
    results_dir: Path, timezone: pytz.BaseTzInfo
) -> list[tuple[Path, datetime]]:
    """Return the result files that sit directly in `results_dir`.

    This flat layout predates day folders, and ICON no longer reads it. Only
    files named exactly like a result file of that layout count; anything else
    is left alone.

    Returns:
        `(path, scheduled_time)` pairs sorted by path, with the scheduled time
        the file is named after converted to UTC. Like the scheduled times in
        the job database these names were taken from, a name without a UTC
        offset is the time in `timezone`.
    """
    flat = []
    for path in results_dir.iterdir():
        try:
            scheduled_time = datetime.fromisoformat(path.name.removesuffix(".h5"))
        except ValueError:
            continue
        if _flat_result_filename(scheduled_time) == path.name and path.is_file():
            flat.append((path, scheduled_time_to_utc(scheduled_time, timezone)))
    return sorted(flat)


def require_day_folder_layout(results_dir: Path, timezone: pytz.BaseTzInfo) -> None:
    """Check that no result file in `results_dir` uses the flat layout.

    Args:
        results_dir: Directory to check.
        timezone: Time zone the flat result file names were created in.

    Raises:
        FlatResultLayoutError: Some result files sit directly in `results_dir`,
            so ICON would not find them.
    """
    if flat := find_flat_result_files(results_dir, timezone):
        raise FlatResultLayoutError(
            f"{len(flat)} result file(s) sit directly in "
            f"{str(results_dir.absolute())!r}, where ICON no longer looks for "
            "them."
        )


def resize_dataset(dataset: h5py.Dataset, next_index: int, axis: int) -> None:
    """Resize a dataset to accommodate writing at a target index.

    Args:
        dataset: HDF5 dataset to resize.
        next_index: Index that must be writable.
        axis: Axis along which to grow.
    """
    dataset.resize(next_index + 1, axis)


def _parameter_value_unchanged(
    dataset: h5py.Dataset,
    value: str | float | bool,  # noqa: FBT001
) -> bool:
    """Return whether `value` equals the dataset's last stored entry."""
    if dataset.shape[0] == 0:
        return False
    last_value = dataset[-1]["value"]
    if isinstance(value, str):
        return last_value.decode() == value
    return last_value == value


def _make_parameter_dataset_extensible(
    parameters_group: h5py.Group, param_id: str
) -> h5py.Dataset:
    """Replace a fixed-size parameter dataset with an extensible copy.

    Parameter datasets are created contiguous to save space. On the
    rare event of a parameter update, it is copied into a new
    extensible dataset.

    Args:
        parameters_group: The file's ``parameters`` group.
        param_id: Name of the dataset to replace.

    Returns:
        The extensible dataset, holding the entries of the old one.
    """
    oldval = cast("h5py.Dataset", parameters_group[param_id])[:]
    del parameters_group[param_id]
    dataset = parameters_group.create_dataset(
        param_id,
        shape=(len(oldval) + 1,),
        maxshape=(None,),
        dtype=oldval.dtype,
    )
    dataset[: len(oldval)] = oldval
    return dataset


def write_hardware_instructions_to_dataset(
    h5file: h5py.File,
    data_point_index: int,
    device_id: str,
    hardware_instructions: str,
) -> None:
    """Append hardware instructions if it changed since the last entry.

    Args:
        h5file: Open HDF5 file handle.
        data_point_index: Index of the current data point.
        device_id: Identifier of the device the hardware instructions are created for.
        hardware_instructions: Serialized hardware instructions to append.
    """
    hw_instructions_dtype = [
        ("index", np.int32),
        ("Sequence", h5py.string_dtype()),
    ]
    hw_instructions_dataset = h5file.require_group(
        "hardware_instructions"
    ).require_dataset(
        device_id,
        shape=(0,),
        maxshape=(None,),
        chunks=True,
        dtype=hw_instructions_dtype,
        **_common_hdf5_dataset_params,
    )

    index = hw_instructions_dataset.shape[0]
    if index > 0:
        _, hw_instructions_old = cast(
            "tuple[int, bytes]", hw_instructions_dataset[index - 1]
        )
        if hw_instructions_old.decode() == hardware_instructions:
            logger.debug("Hardware instructions didn't change.")
            return

    resize_dataset(hw_instructions_dataset, next_index=index, axis=0)

    hw_instructions_dataset[index] = (
        data_point_index,
        hardware_instructions,
    )


def write_scan_parameters_and_timestamp_to_dataset(
    h5file: h5py.File,
    data_point_index: int,
    scan_params: dict[str, DatabaseValueType],
    timestamp: str,
    number_of_data_points: int,
) -> None:
    """Write scan parameters and timestamp to the 'scan_parameters' dataset.

    Args:
        h5file: Open HDF5 file handle.
        data_point_index: Index of the current data point.
        scan_params: Parameter values for this data point.
        timestamp: Acquisition timestamp (ISO string).
        number_of_data_points: Current total number of stored data points.
    """
    scan_parameter_dtype = [
        ("timestamp", "S26"),  # timestamps are strings of length 26
        *[(key, np.float64) for key in scan_params],
    ]
    scan_params_dataset = h5file.require_dataset(
        "scan_parameters",
        shape=(number_of_data_points, 1),
        maxshape=(None, 1),
        chunks=True,
        dtype=scan_parameter_dtype,
        **_common_hdf5_dataset_params,
    )

    if data_point_index >= number_of_data_points:
        resize_dataset(scan_params_dataset, next_index=data_point_index, axis=0)

    parameter_values = tuple(scan_params[key] for key in scan_params)
    scan_params_dataset[data_point_index] = (
        timestamp,
        *parameter_values,
    )


def write_results_to_dataset(
    h5file: h5py.File,
    data_point_index: int,
    result_channels: dict[str, float],
    device_id: str,
    number_of_data_points: int,
) -> None:
    """Write scalar result channels into the 'result_channels' dataset.

    Args:
        h5file: Open HDF5 file handle.
        data_point_index: Index of the current data point.
        result_channels: Mapping of channel name to float value.
        device_id: ID of the device the data was read out from.
        number_of_data_points: Current total number of stored data points.
    """
    if not result_channels:
        return

    sorted_keys = sorted(result_channels)

    result_dataset = get_result_channels_dataset(
        h5file=h5file,
        result_channels=sorted_keys,
        device_id=device_id,
        number_of_data_points=number_of_data_points,
    )

    if set(result_dataset.dtype.names) != set(sorted_keys):
        raise RuntimeError(
            f"Result channels changed from {list(result_dataset.dtype.names)} to "
            f"{sorted_keys}"
        )

    if data_point_index >= number_of_data_points:
        resize_dataset(result_dataset, next_index=data_point_index, axis=0)

    result_dataset[data_point_index] = tuple(result_channels[k] for k in sorted_keys)


def write_shot_channels_to_datasets(
    h5file: h5py.File,
    data_point_index: int,
    device_id: str,
    shot_channels: dict[str, list[int]],
    number_of_data_points: int,
    number_of_shots: int,
) -> None:
    """Write per-shot data into datasets under the 'shot_channels' group.

    Args:
        h5file: Open HDF5 file handle.
        data_point_index: Index of the current data point.
        device_id: ID of the device this data is coming from.
        shot_channels: Mapping of channel to per-shot integers.
        number_of_data_points: Current total number of stored data points.
        number_of_shots: Expected number of shots per channel.
    """
    # Filter empty shot channels (e.g. from subordonate devices):
    shot_channels = {key: val for key, val in shot_channels.items() if val}
    if not shot_channels:
        return
    shot_group = h5file.require_group("shot_channels").require_group(device_id)
    for key, value in shot_channels.items():
        shot_dataset = shot_group.require_dataset(
            key,
            shape=(number_of_data_points, number_of_shots),
            maxshape=(None, number_of_shots),
            dtype=np.float64,
            chunks=True,
            **_common_hdf5_dataset_params,
        )

        if data_point_index >= number_of_data_points:
            resize_dataset(shot_dataset, next_index=data_point_index, axis=0)
        shot_dataset[data_point_index] = value


def write_vector_channels_to_datasets(
    h5file: h5py.File,
    data_point_index: int,
    device_id: str,
    vector_channels: dict[str, list[float]],
) -> None:
    """Write vector channel data under the 'vector_channels' group.

    Creates one dataset per channel per data point.

    Args:
        h5file: Open HDF5 file handle.
        device_id: ID of the device this data is coming from.
        data_point_index: Index of the current data point.
        vector_channels: Mapping of channel to vector of floats.
    """
    vector_group = h5file.require_group("vector_channels").require_group(device_id)
    for channel_name, vector in vector_channels.items():
        channel_group = vector_group.require_group(channel_name)
        # Don't create a dataset for empty vector data.
        if str(data_point_index) not in channel_group and vector:
            channel_group.create_dataset(
                str(data_point_index),
                data=vector,
                **_common_hdf5_dataset_params,
            )


class ExperimentDataRepository:
    """Repository for HDF5-based experiment data.

    Manages HDF5 file creation and updates (metadata, results, parameters), with
    hdf5-level locking to support concurrent writers.

    Initialize the data container for a new job by calling :meth:`initialize_for_job_id`.
    Initialization is required before any read/write operation is triggered.
    """

    def __init__(
        self,
        paths: ResultPaths,
        timeout: float,
        job_repository: JobRepository,
        emit_queue: "EmitQueue",
    ) -> None:
        self.paths = paths
        self.timeout = timeout
        self._job_repository = job_repository
        self.emit_queue = emit_queue

    def initialize_for_job_id(self, *, job_id: int) -> None:
        """Create the file in the day folder of the job's scheduled time.

        Args:
            job_id: Job identifier.

        Raises:
            ResultsDirectoryNotFoundError: The configured results directory does
                not exist.
        """
        self.paths.require()
        h5_path = self.paths.by_job_id(job_id)
        h5_path.parent.mkdir(exist_ok=True)
        with h5_open(
            h5_path,
            HDF5FileMode.CREATE_OR_FAIL,
            fs_strategy="page",
            fs_persist=True,
            fs_page_size=65536,
            timeout=self.timeout,
        ):
            pass

    def update_metadata_by_job_id(
        self,
        *,
        job_id: int,
        number_of_shots: int,
        repetitions: int,
        readout_metadata: list[tuple[str, ReadoutMetadata]],
        local_parameter_timestamp: datetime | None = None,
        parameters: list[ScanParameter] | None = None,
    ) -> None:
        """Create or update HDF5 metadata for a job.

        Initializes datasets, sets file-level attributes, and stores plot window
        metadata for result/shot/vector channels.

        Args:
            job_id: Job identifier.
            device_id: ID of the device the metadata is about.
            number_of_shots: Shots per data point.
            repetitions: Number of repetitions.
            readout_metadata: Plot/window/channel metadata per device (device_id, metadata pairs).
            local_parameter_timestamp: Optional timestamp for local parameters.
            parameters: Scan parameters.
        """
        h5_path = self.paths.by_job_id(job_id)
        job = self._job_repository.get_job_by_id(
            job_id=job_id, load_experiment_source=True
        )

        with h5_open(
            h5_path, HDF5FileMode.READ_WRITE_OR_FAIL, timeout=self.timeout
        ) as h5file:
            prepare_readout_metadata(
                h5file,
                job_id=job_id,
                experiment_id=job.experiment_source.experiment_id,
                number_of_shots=number_of_shots,
                repetitions=repetitions,
                readout_metadata=readout_metadata,
                local_parameter_timestamp=local_parameter_timestamp,
                parameters=parameters or [],
            )

        metadata_key_remap = {
            "readout_channel_windows": "result_channels",
            "shot_channel_windows": "shot_channels",
            "vector_channel_windows": "vector_channels",
        }
        self.emit_queue.put(
            {
                "event": f"experiment_{job_id}_metadata",
                "data": [
                    {
                        "device_id": device_id,
                        "readout_metadata": {
                            metadata_key_remap[key]: val
                            for key, val in asdict(metadata).items()
                            if key in metadata_key_remap
                        },
                    }
                    for device_id, metadata in readout_metadata
                ],
            }
        )

    def write_experiment_data_by_job_id(
        self,
        *,
        job_id: int,
        data_point: ExperimentDataPoint,
    ) -> None:
        """Append a complete data point to the HDF5 file and emit an event.

        Writes scan parameters, result/shot/vector channels, and hardware instructions.
        For a data point that failed on the device, only the hardware instructions,
        the scan parameter values and the error are written, and no event is emitted.

        Args:
            job_id: Job identifier.
            data_point: Data point payload to append.
        """
        h5_path = self.paths.by_job_id(job_id)

        with h5_open(
            h5_path, HDF5FileMode.READ_WRITE_OR_FAIL, timeout=self.timeout
        ) as h5file:
            write_experiment_data_point(h5file, data_point)
        logger.debug("Appended data to %s", h5_path)

        if data_point.failed:
            return

        self.emit_queue.put(
            {
                "event": f"experiment_{job_id}",
                "data": asdict(data_point),
            }
        )

    def write_parameter_update_by_job_id(
        self,
        *,
        job_id: int,
        timestamp: str,
        parameter_values: dict[str, str | int | float | bool],
    ) -> None:
        """Append parameter updates under the 'parameters' group.

        Appends only when the value changed from the last entry.

        Args:
            job_id: Job identifier.
            timestamp: ISO timestamp string.
            parameter_values: Mapping of parameter id to value.
        """
        h5_path = self.paths.by_job_id(job_id)
        parameter_updates = {}
        with h5_open(
            h5_path, HDF5FileMode.READ_WRITE_OR_FAIL, timeout=self.timeout
        ) as h5file:
            parameters_group = h5file.require_group("parameters")

            for param_id, value in parameter_values.items():
                dtype = [("timestamp", "S26"), ("value", get_hdf5_dtype(value))]

                if param_id in parameters_group:
                    ds = cast("h5py.Dataset", parameters_group[param_id])
                    if _parameter_value_unchanged(ds, value):
                        continue

                    index = ds.shape[0]
                    if ds.chunks is None:
                        # ds is fixed-size. Replace it with resizeable copy of itself.
                        ds = _make_parameter_dataset_extensible(
                            parameters_group, param_id
                        )
                    else:
                        resize_dataset(ds, next_index=index, axis=0)
                else:
                    # create fixed sized dataset which gets replaced with resizeable dataset on demand.
                    ds = parameters_group.create_dataset(
                        param_id,
                        shape=(1,),
                        dtype=dtype,
                    )
                    index = 0

                ds[index] = (timestamp.encode(), value)
                parameter_updates[param_id] = ParameterValue(timestamp, value)

            logger.debug(
                "Wrote parameter update for job %d at %s",
                job_id,
                timestamp,
            )
        self.emit_queue.put(
            {
                "event": f"experiment_params_{job_id}",
                "data": {
                    param_id: asdict(val) for param_id, val in parameter_updates.items()
                },
            }
        )

    def get_experiment_data_by_job_id(
        self,
        *,
        job_id: int,
        max_transfer_bytes: int = DEFAULT_MAX_TRANSFER_BYTES,
        include_hardware_instructions: bool = False,
        include_all_shots: bool = False,
    ) -> ExperimentData:
        """Load stored data for a job from its HDF5 file.

        When loading all data would exceed *max_transfer_bytes*, only the
        last N data points that fit within the budget are returned.  The
        budget is estimated from HDF5 metadata (channel count, shots per
        channel) without reading actual data.

        Args:
            job_id: Job identifier.
            max_transfer_bytes: Approximate cap on the serialised payload
                size in bytes.  Defaults to 4 MB.
            include_hardware_instructions: If True, load ``hardware_instructions`` entries
                into ``hardware_instructions``.  Defaults to False — those blobs are
                large (~27 KB each, one per changed point) and are omitted
                from the default RPC response.
            include_all_shots: If True, return the raw shots of every data point.
                Defaults to False, which returns only the newest data point's
                shots.

        Returns:
            Experiment data payload suitable for the API.
        """
        h5_path = self.paths.by_job_id(job_id)

        if not Path(h5_path).exists():
            logger.warning("The file %s does not exist.", h5_path)
            return ExperimentData()

        with h5_open(h5_path, HDF5FileMode.READ_ONLY, timeout=self.timeout) as h5file:
            return load_experiment_data(
                h5file,
                max_transfer_bytes,
                include_hardware_instructions=include_hardware_instructions,
                include_all_shots=include_all_shots,
            )

    def get_hardware_instructions(
        self,
        *,
        device_id: str,
        job_id: int | None = None,
        index: int | None = None,
    ) -> str | None:
        """Return stored hardware instructions (the serialized sequence JSON).

        Args:
            device_id: Id of the devices for which to return the hardware instructions
            job_id: Job to read from. Defaults to the most recent job with
                stored hardware instructions, looking no further back than the
                ``MOST_RECENT_JOB_RUNS`` most recent runs.
            index: Data point index within the job. Defaults to the last stored
                entry. Instructions are stored deduplicated (one entry per
                change), so the entry active at *index* is returned.

        Returns:
            The serialized hardware instructions, or None when nothing is
            stored for the requested scope.
        """
        if job_id is not None:
            try:
                paths = [self.paths.by_job_id(job_id)]
            except NoResultFound:
                return None
        else:
            paths = self.paths.recent_paths()

        for path in paths:
            if not path.is_file():
                continue
            instructions = _read_hardware_instructions(
                path, device_id=device_id, index=index, timeout=self.timeout
            )
            if instructions is not None:
                return instructions
        return None


def _read_hardware_instructions(
    path: Path, *, device_id: str, index: int | None, timeout: float
) -> str | None:
    """Read the instructions entry active at *index* (last entry if None).

    Only the requested entry is read: the stored blobs are tens of kilobytes
    each and a scan stores one per change, so reading the whole dataset to
    return a single sequence would transfer megabytes.
    """
    with h5_open(path, HDF5FileMode.READ_ONLY, timeout=timeout) as h5file:
        dataset = h5file.get("hardware_instructions", {}).get(device_id)
        if not isinstance(dataset, h5py.Dataset) or dataset.shape[0] == 0:
            return None

        entry_index = dataset.shape[0] - 1
        if index is not None:
            # The entry active at *index* is the last one stored at or before
            # it. Scanning rather than bisecting keeps that true even if
            # entries are ever stored out of order, as re-taking a data point
            # would do.
            change_indices = cast("npt.NDArray[np.int32]", dataset.fields("index")[:])
            positions = np.flatnonzero(change_indices <= index)
            if positions.size == 0:
                return None
            entry_index = int(positions[-1])

        return cast("bytes", dataset[entry_index]["Sequence"]).decode()


def prepare_readout_metadata(
    h5file: h5py.File,
    *,
    job_id: int,
    experiment_id: str,
    number_of_shots: int,
    repetitions: int,
    readout_metadata: list[tuple[str, ReadoutMetadata]],
    local_parameter_timestamp: datetime | None,
    parameters: list[ScanParameter],
) -> None:
    h5file.attrs["version"] = SCHEMA_VERSION
    h5file.attrs["number_of_data_points"] = 0
    h5file.attrs["number_of_shots"] = number_of_shots
    h5file.attrs["experiment_id"] = experiment_id
    h5file.attrs["job_id"] = job_id
    h5file.attrs["repetitions"] = repetitions
    h5file.attrs["realtime_scan"] = contains_realtime_parameter(parameters)

    if local_parameter_timestamp is not None:
        h5file.attrs["local_parameter_timestamp"] = local_parameter_timestamp

    scan_parameter_dtype = [
        ("timestamp", "S26"),
        *[
            (param.variable_id, np.float64)
            for param in parameters
            if not param.realtime
        ],
    ]
    h5file.create_dataset(
        "scan_parameters",
        shape=(0, 1),
        maxshape=(None, 1),
        dtype=scan_parameter_dtype,
        chunks=True,
        **_common_hdf5_dataset_params,
    )

    for parameter in parameters:
        if parameter.device is not None:
            h5file["scan_parameters"].attrs[parameter.unique_id()] = (
                f"name={parameter.device.name} url={parameter.device.url}"
                f"description={parameter.device.description}"
            )

    for device_id, metadata in readout_metadata:
        if metadata.readout_channel_names:
            result_dataset = get_result_channels_dataset(
                h5file=h5file,
                device_id=device_id,
                result_channels=metadata.readout_channel_names,
            )
            result_dataset.attrs["Plot window metadata"] = json.dumps(
                [asdict(w) for w in metadata.readout_channel_windows]
            )

        shot_group = h5file.require_group("shot_channels").require_group(device_id)
        shot_group.attrs["Plot window metadata"] = json.dumps(
            [asdict(w) for w in metadata.shot_channel_windows]
        )

        vector_group = h5file.require_group("vector_channels").require_group(device_id)
        vector_group.attrs["Plot window metadata"] = json.dumps(
            [asdict(w) for w in metadata.vector_channel_windows]
        )


def write_experiment_data_point(
    h5file: h5py.File, data_point: ExperimentDataPoint
) -> None:
    try:
        number_of_shots: int = h5file.attrs["number_of_shots"]
        number_of_data_points: int = h5file.attrs["number_of_data_points"]
    except KeyError:
        raise KeyError(
            "Metadata does not contain relevant information. Please use "
            "ExperimentDataRepository.update_metadata_by_job_id first!"
        ) from None

    if data_point.failed:
        # Only keep what is needed to troubleshoot the failure. Writing the scan
        # parameters to their dataset would count the data point and show it with
        # empty readouts, so they are stored as an attribute instead.
        for device_data in data_point.device_data:
            write_hardware_instructions_to_dataset(
                h5file=h5file,
                data_point_index=data_point.index,
                device_id=device_data.device_id,
                hardware_instructions=device_data.hardware_instructions,
            )
        h5file.attrs["failed_data_point_index"] = data_point.index
        h5file.attrs["failed_data_point_scan_parameters"] = json.dumps(
            data_point.scan_params
        )
        h5file.attrs["hardware_error_message"] = "\n".join(
            f"{device_data.device_id}: {device_data.readouts.message}"
            for device_data in data_point.device_data
            if isinstance(device_data.readouts, HardwareProcessingError)
        )
        return

    write_scan_parameters_and_timestamp_to_dataset(
        h5file=h5file,
        data_point_index=data_point.index,
        scan_params=data_point.scan_params,
        timestamp=data_point.timestamp,
        number_of_data_points=number_of_data_points,
    )
    for device_data in data_point.device_data:
        # Failed data points returned above, so every device has readouts.
        readouts = cast("Readouts", device_data.readouts)
        write_results_to_dataset(
            h5file=h5file,
            data_point_index=data_point.index,
            device_id=device_data.device_id,
            result_channels=readouts.result_channels,
            number_of_data_points=number_of_data_points,
        )

        write_shot_channels_to_datasets(
            h5file=h5file,
            data_point_index=data_point.index,
            device_id=device_data.device_id,
            shot_channels=readouts.shot_channels,
            number_of_data_points=number_of_data_points,
            number_of_shots=number_of_shots,
        )

        write_vector_channels_to_datasets(
            h5file=h5file,
            device_id=device_data.device_id,
            data_point_index=data_point.index,
            vector_channels=readouts.vector_channels,
        )

        write_hardware_instructions_to_dataset(
            h5file=h5file,
            data_point_index=data_point.index,
            device_id=device_data.device_id,
            hardware_instructions=device_data.hardware_instructions,
        )

    if data_point.index >= number_of_data_points:
        h5file.attrs["number_of_data_points"] = data_point.index + 1


def load_lagacy_channel(h5file: h5py.File, name: str) -> list[tuple[str, h5py.Dataset]]:
    channel = h5file.get(name)
    return [] if channel is None else [("zedboard", channel)]


def _stored_vector_indices(channel_group: h5py.Group, start_index: int) -> list[int]:
    """Return the sorted indices >= start_index of the vector channel group."""
    names: list[bytes] = []
    channel_group.id.links.iterate(names.append)
    return sorted(index for index in map(int, names) if index >= start_index)


def load_experiment_data(  # noqa: C901
    h5file: h5py.File,
    max_transfer_bytes: int = DEFAULT_MAX_TRANSFER_BYTES,
    *,
    include_hardware_instructions: bool = False,
    include_all_shots: bool = False,
) -> ExperimentData:
    """Load stored data for a job from its HDF5 file.

    When loading all data would exceed *max_transfer_bytes*, only the
    last N data points that fit within the budget are returned.  The
    budget is estimated from HDF5 metadata (channel count, shots per
    channel) without reading actual data.

    Args:
        h5file: File to load from.
        max_transfer_bytes: Approximate cap on the serialised payload
            size in bytes.  Defaults to 4 MB.
        include_hardware_instructions: Whether to include hardware instructions.
        include_all_shots: If True, return the raw shots of every data point.
            Defaults to False, which returns only the newest data point's
            shots.

    Returns:
        Experiment data payload suitable for the API.
    """
    version = h5file.attrs.get("version")
    total = int(h5file.attrs.get("number_of_data_points", 0))
    data = ExperimentData(
        realtime_scan=bool(h5file.attrs.get("realtime_scan", False)),
        total_data_points=total,
    )
    shot_channels_groups: list[tuple[str, h5py.Group]] = (
        list(h5file.get("shot_channels", {}).items())
        if version == SCHEMA_VERSION
        else load_lagacy_channel(h5file, "shot_channels")
    )
    result_channel_datasets: list[tuple[str, h5py.Dataset]] = (
        list(h5file.get("result_channels", {}).items())
        if version == SCHEMA_VERSION
        else load_lagacy_channel(h5file, "result_channels")
    )
    scan_parameters: h5py.Dataset | None = h5file.get("scan_parameters")
    vector_channels_groups: list[tuple[str, h5py.Group]] = list(
        h5file.get("vector_channels", {}).items()
        if version == SCHEMA_VERSION
        else load_lagacy_channel(h5file, "vector_channels")
    )

    # Estimate bytes per data point from HDF5 metadata
    bytes_per_point = estimate_bytes_per_data_point(
        shot_channels_groups if include_all_shots else [],
        result_channel_datasets,
        vector_channels_groups,
        scan_parameters,
    )

    max_data_points = max_transfer_bytes // bytes_per_point
    start_index = max(0, total - max_data_points)
    if start_index > 0:
        logger.info(
            "Loading last %d of %d data points (~%d bytes/point, %d MB budget)",
            total - start_index,
            total,
            bytes_per_point,
            max_transfer_bytes // 1_000_000,
        )

    if scan_parameters is not None:
        scan_parameters: npt.NDArray = scan_parameters[start_index:]  # type: ignore
        data.scan_parameters = {
            param: {
                start_index + i: value[0].item().decode()
                if isinstance(value[0], np.bytes_)
                else value[0].item()
                for i, value in enumerate(scan_parameters[param])
            }
            for param in cast("tuple[str, ...]", scan_parameters.dtype.names)
        }
    device_data: dict[str, ExperimentDeviceData] = {}

    for device_id, result_channel_dataset in result_channel_datasets:
        plot_metadata: str | None = result_channel_dataset.attrs.get(
            "Plot window metadata"
        )
        d = device_data.setdefault(device_id, ExperimentDeviceData(device_id))
        if plot_metadata:
            d.plot_windows.result_channels = [
                PlotWindowMetadata(**w) for w in json.loads(plot_metadata)
            ]
        result_channels = cast("npt.NDArray[Any]", result_channel_dataset[start_index:])  # type: ignore
        d.readouts.result_channels = {
            channel_name: dict(
                enumerate(
                    cast("list[float]", result_channels[channel_name].tolist()),
                    start=start_index,
                )
            )
            for channel_name in cast("tuple[str, ...]", result_channels.dtype.names)
        }

    # Convert shot channels into dicts with index as key
    shot_start_index = start_index if include_all_shots else max(start_index, total - 1)
    for device_id, shot_channels_group in shot_channels_groups:
        plot_metadata = shot_channels_group.attrs.get("Plot window metadata")
        d = device_data.setdefault(device_id, ExperimentDeviceData(device_id))
        d.plot_windows.shot_channels = [
            PlotWindowMetadata(**w)
            for w in (json.loads(plot_metadata) if plot_metadata else [])
        ]
        d.readouts.shot_channels = {
            key: dict(
                enumerate(  # type: ignore[call-overload]
                    value[shot_start_index:].tolist(), start=shot_start_index
                )
            )
            for key, value in cast(
                "Sequence[tuple[str, h5py.Dataset]]", shot_channels_group.items()
            )
        }

    for device_id, vector_channels_group in vector_channels_groups:
        plot_metadata_s: str = vector_channels_group.attrs.get(
            "Plot window metadata", "[]"
        )
        d = device_data.setdefault(device_id, ExperimentDeviceData(device_id))
        d.plot_windows.vector_channels = [
            PlotWindowMetadata(**w) for w in json.loads(plot_metadata_s)
        ]
        d.readouts.vector_channels = {
            channel_name: {
                index: cast("h5py.Dataset", vector_group[str(index)])[:].tolist()
                for index in _stored_vector_indices(vector_group, start_index)
            }
            for channel_name, vector_group in cast(
                "Sequence[tuple[str, h5py.Group]]",
                vector_channels_group.items(),
            )
        }

    fits = _read_fits_from_hdf5(h5file)
    for device_id, fit in fits.items():
        d = device_data.setdefault(device_id, ExperimentDeviceData(device_id))
        d.fits = fit
    if include_hardware_instructions:
        hw_instruction_dataset: list[tuple[str, h5py.Dataset]] = (
            list(h5file.get("hardware_instructions", {}).items())
            if version == SCHEMA_VERSION
            else load_lagacy_channel(h5file, "hardware_instructions")
        )
        for device_id, hw_instructions in hw_instruction_dataset:
            d = device_data.setdefault(device_id, ExperimentDeviceData(device_id))
            d.hardware_instructions = [
                (cast("np.int32", entry["index"]).item(), entry["Sequence"].decode())
                for entry in hw_instructions
            ]
    data.parameters = extract_parameter_values(h5file)
    data.device_data = list(device_data.values())
    return data


def extract_parameter_values(
    h5file: h5py.File,
) -> dict[str, ParameterValue]:
    def last_value(d: h5py.Dataset) -> ParameterValue:
        ts, val = d[-1].tolist()
        if isinstance(val, bytes):
            val = val.decode()
        return ParameterValue(timestamp=ts.decode(), value=val)

    parameters_group = h5file.get("parameters")
    if parameters_group is None:
        return {}

    # param_ids may contain '/' which h5py treats as path separators, creating
    # nested groups instead of flat datasets — use visititems to collect all leaves
    result: dict[str, ParameterValue] = {}

    def visitor(name: str, obj: h5py.HLObject) -> None:
        if isinstance(obj, h5py.Dataset):
            result[name] = last_value(obj)

    parameters_group.visititems(visitor)
    return result


def get_hdf5_dtype(
    value: str | float | bool,  # noqa: FBT001
) -> type[np.float64 | np.bool | np.int64] | h5py.Datatype:
    """Return the HDF5-compatible dtype."""
    if isinstance(value, str):
        return h5py.string_dtype()
    if isinstance(value, bool):
        return np.bool
    if isinstance(value, int):
        return np.int64
    if isinstance(value, float):
        return np.float64

    raise TypeError(f"Unsupported parameter type: {type(value)}")


def get_result_channels_dataset(
    h5file: h5py.File,
    result_channels: list[str],
    device_id: str,
    number_of_data_points: int = 0,
) -> h5py.Dataset:
    """Return the 'result_channels' dataset, creating it if it does not exist yet."""
    sorted_result_channels = sorted(result_channels)
    result_dtype = np.dtype([(key, np.float64) for key in sorted_result_channels])

    return h5file.require_group("result_channels").require_dataset(
        device_id,
        shape=(number_of_data_points,),
        maxshape=(None,),
        dtype=result_dtype,
        chunks=True,
        **_common_hdf5_dataset_params,
    )


@contextmanager
def _in_process_lock(path: Path, timeout: float) -> Generator[None]:
    """Acquire the process-wide lock guarding `path`.

    The lock is required because libhdf5 produces a segfault under certain
    sequences of operations on the same file from within one process,
    see https://github.com/h5py/h5py/issues/2920.

    Args:
        path: Path of the HDF5 file to guard.
        timeout: Seconds to wait for the lock.

    Raises:
        TimeoutError: The lock was not acquired within `timeout`.
    """
    lock = _file_locks.setdefault(str(path.resolve()), threading.RLock())
    if not lock.acquire(timeout=timeout):
        raise TimeoutError(
            f"Timed out after {timeout} s waiting for in-process access to {path}."
        )
    try:
        yield
    finally:
        lock.release()


def _h5_open_with_retry(
    path: Path, mode: HDF5FileMode, *, deadline: float, **kwargs: Any
) -> h5py.File:
    """Open `path`, retrying while another process holds the OS file lock.

    Args:
        path: Path to the HDF5 file.
        mode: Passed to `h5py.File`.
        deadline: Bounds the wait to an absolute time (monotonic) in seconds.
        kwargs: Passed to `h5py.File`.

    Returns:
        The open `h5py.File`.

    Raises:
        TimeoutError: The OS file lock was still held at `deadline`.
        OSError: The file could not be opened for any other reason.
    """
    interval = _H5_FILE_OPEN_POLL_INTERVAL
    for attempt in itertools.count(1):
        try:
            h5file = _h5_open_once(path, mode, **kwargs)
            break
        except OSFileLockError as exc:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"Timed out waiting for the HDF5 file lock "
                    f"on {path} (mode {mode!r}, {attempt} attempts)."
                ) from exc
            logger.debug(
                "HDF5 file %s (mode=%s) is locked; retrying in %.2f s.",
                path,
                mode,
                min(interval, remaining),
            )
            time.sleep(min(interval, remaining))
            interval = min(interval * 2, _H5_FILE_OPEN_MAX_POLL_INTERVAL)

    if attempt > 1:
        logger.info(
            "Opened HDF5 file %s (mode=%s) after %d attempts.", path, mode, attempt
        )
    return h5file


def _is_file_lock_error(exc: OSError) -> bool:
    """Return whether `exc` is HDF5 failing to acquire the OS file lock."""
    if exc.errno in {errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK}:
        return True
    return exc.errno is None and "unable to lock file" in str(exc).lower()


def _h5_open_once(path: Path, mode: HDF5FileMode, **kwargs: Any) -> h5py.File:
    try:
        h5file = h5py.File(str(path), mode, **kwargs)
    except OSError as exc:
        if _is_file_lock_error(exc):
            raise OSFileLockError(
                f"HDF5 file {path} is locked by another process (mode {mode!r})."
            ) from exc
        raise
    return h5file


@contextmanager
def h5_open(
    path: Path, mode: HDF5FileMode, *, timeout: float, **kwargs: Any
) -> Generator[h5py.File]:
    """Open an HDF5 file under a process-wide per-file lock.

    Opens of the same file are serialised within this process by a per-file
    lock; different files proceed in parallel. The OS-native HDF5 lock may still
    be held by another process, in which case the open is retried with a capped
    backoff. Every other failure is permanent and raised immediately.

    Args:
        path: Path of the HDF5 file.
        mode: Mode passed to `h5py.File`.
        timeout: Seconds to wait in total, for the in-process lock and the file
            lock together.
        kwargs: Additional arguments passed to `h5py.File`.

    Yields:
        The open `h5py.File`.

    Raises:
        TimeoutError: The file could not be opened within `timeout` due to locking.
        OSError: The file could not be opened for any other reason.
    """
    deadline = time.monotonic() + timeout

    with (
        _in_process_lock(path, timeout=timeout),
        _h5_open_with_retry(path, mode, deadline=deadline, **kwargs) as h5file,
    ):
        yield h5file


def _read_fits_from_hdf5(
    h5file: h5py.File,
) -> dict[str, dict[str, FitResult]]:
    """Read all fit results from an HDF5 file."""
    if "fits" not in h5file:
        return {}

    fits_group = cast("h5py.Group", h5file["fits"])

    def load_device(group: h5py.Group) -> dict[str, FitResult]:
        return {
            channel_name: FitResult(
                **json.loads(cast("str", channel_group.attrs["fit_result"]))
            )
            for channel_name, channel_group in group.items()
        }

    version = h5file.attrs.get("version")
    if version != SCHEMA_VERSION:
        channels = load_device(fits_group)
        return {"zedboard": channels} if channels else {}

    return {device_id: load_device(device) for device_id, device in fits_group.items()}


def write_fit_result_by_job_id(
    *,
    paths: ResultPaths,
    job_id: int,
    fit_results: list[tuple[str, FitResult]],
    timeout: float,
) -> None:
    """Write a fit result into the HDF5 file for a job.

    Creates or overwrites the ``fits/<result_channel>`` group.

    Args:
        paths: Result paths of the job's result files.
        job_id: Job identifier.
        fit_results: The fit result to persist (device_id, FitResult tuples).
        timeout: Seconds to wait for a lock on hdf5 files.
    """
    h5_path = paths.by_job_id(job_id)
    with h5_open(h5_path, HDF5FileMode.READ_WRITE_OR_FAIL, timeout=timeout) as h5file:
        for device_id, fit_result in fit_results:
            fits_group = h5file.require_group("fits").require_group(device_id)
            channel = fit_result.result_channel
            if channel in fits_group:
                del fits_group[channel]
            grp = fits_group.create_group(channel)
            grp.attrs["fit_result"] = json.dumps(asdict(fit_result))


def get_fit_results_by_job_id(
    *, paths: ResultPaths, job_id: int, timeout: float
) -> dict[str, dict[str, FitResult]]:
    """Read all fit results for a job from its HDF5 file.

    Args:
        paths: Result paths of the job's result files.
        job_id: Job identifier.
        timeout: Seconds to wait for a lock on hdf5 files.

    Returns:
        Dict mapping result channel names to their fit result dicts.
    """
    h5_path = paths.by_job_id(job_id)
    if not h5_path.exists():
        return {}

    with h5_open(h5_path, HDF5FileMode.READ_ONLY, timeout=timeout) as h5file:
        return _read_fits_from_hdf5(h5file)


def delete_fit_result_by_job_id(
    *,
    paths: ResultPaths,
    job_id: int,
    result_channel: str,
    device_id: str,
    timeout: float,
) -> None:
    """Delete a fit result for a specific channel from the HDF5 file.

    Args:
        paths: Result paths of the job's result files.
        job_id: Job identifier.
        result_channel: Name of the result channel whose fit to delete.
        device_id: ID of the device for which to delete the fits
        timeout: Seconds to wait for a lock on hdf5 files.
    """
    h5_path = paths.by_job_id(job_id)
    with h5_open(h5_path, HDF5FileMode.READ_WRITE_OR_FAIL, timeout=timeout) as h5file:
        fits = h5file.get("fits", {}).get(device_id)
        if fits is not None and result_channel in fits:
            del fits[result_channel]


def estimate_bytes_per_data_point(
    shot_channels_groups: list[tuple[str, h5py.Group]],
    result_channel_datasets: list[tuple[str, h5py.Dataset]],
    vector_channels_groups: list[tuple[str, h5py.Group]],
    scan_parameters: h5py.Dataset | None,
) -> int:
    """Estimate the serialised size of one data point from HDF5 metadata."""
    bytes_per_point = (
        sum(
            ds.shape[1] * ds.dtype.itemsize
            for _, device in shot_channels_groups
            for ds in device.values()
        )
        + sum(ds.dtype.itemsize for _, ds in result_channel_datasets)
        + (scan_parameters.dtype.itemsize if scan_parameters is not None else 0)
    )

    def vector_bytes(channel_group: h5py.Group) -> int:
        try:
            sample = channel_group[channel_group.id.get_objname_by_idx(0)]
        except RuntimeError:  # empty group
            return 0
        return sample.shape[0] * sample.dtype.itemsize

    # Assumes every data point stores a vector of the sampled size
    bytes_per_point += sum(
        vector_bytes(channel_group)
        for _, device in vector_channels_groups
        for channel_group in device.values()
    )
    # JSON serialisation roughly doubles the raw size
    return max(bytes_per_point * 2, 1)

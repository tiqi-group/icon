import asyncio
import json
from dataclasses import asdict
from typing import Any

import pydase
from sqlalchemy.exc import NoResultFound

from icon.server.data_access.experiment_data import FitResult
from icon.server.data_access.repositories.experiment_data_repository import (
    DEFAULT_MAX_TRANSFER_BYTES,
    ExperimentDataRepository,
    delete_fit_result_by_job_id,
    write_fit_result_by_job_id,
)
from icon.server.fitting import run_curve_fit
from icon.server.fitting.fit_runner import make_fit_error
from icon.server.fitting.scan_axis import FitInputError, FitScanAxis, aligned_fit_data
from icon.server.web_server.socketio_emit_queue import emit_queue

__all__ = ["ExperimentDataController"]


def _run_job_fit(
    *,
    job_id: int,
    device_id: str,
    result_channel: str,
    func_type: str,
    x_range: list[float] | None,
    init: dict[str, float] | None,
) -> FitResult:
    try:
        axis = FitScanAxis.for_job(job_id)
        data = ExperimentDataRepository.get_experiment_data_by_job_id(job_id=job_id)
        x, y = aligned_fit_data(
            data, axis.recorded_values(data), device_id, result_channel
        )
    except FitInputError as exc:
        return make_fit_error(result_channel, func_type, x_range, init or {}, str(exc))
    except NoResultFound:
        return make_fit_error(
            result_channel,
            func_type,
            x_range,
            init or {},
            "No recorded data for this job.",
        )
    return run_curve_fit(
        x=x,
        y=y,
        result_channel=result_channel,
        func_type=func_type,  # type: ignore[arg-type]
        x_range=x_range,
        init=init,
    )


class ExperimentDataController(pydase.DataService):
    """Controller for accessing stored experiment data.

    Provides API methods to fetch experiment data associated with jobs.
    """

    async def get_experiment_data_by_job_id(
        self,
        job_id: int,
        max_transfer_bytes: int = DEFAULT_MAX_TRANSFER_BYTES,
        *,
        include_hardware_instructions: bool = False,
        include_all_shots: bool = False,
    ) -> str:
        """Return experiment data for a given job.

        Args:
            job_id: The unique identifier of the job.
            max_transfer_bytes: Approximate cap on the serialised payload
                size in bytes.  The number of data points loaded is
                derived from HDF5 metadata so that the response stays
                within this budget.  Defaults to
                ``DEFAULT_MAX_TRANSFER_BYTES``.
            include_hardware_instructions: If True, include per-point pulse
                ``hardware_instructions`` blobs in the response.  Defaults to False
                because those strings dominate the payload for large scans
                (~tens of MB) and are not needed for plotting/fitting; live
                updates still carry ``hardware_instructions`` per data point.
            include_all_shots: If True, include the raw shots of every data
                point.  Defaults to False, which returns only the newest data
                point's shots because one array per point per channel dominates
                the payload; live updates still carry the shots of each new
                data point.

        Returns:
            The experiment data linked to the job as a JSON string representing an
            [ExperimentData][icon.server.data_access.repositories.experiment_data_repository.ExperimentData]
            instance.
        """
        result = await asyncio.to_thread(
            ExperimentDataRepository.get_experiment_data_by_job_id,
            job_id=job_id,
            max_transfer_bytes=max_transfer_bytes,
            include_hardware_instructions=include_hardware_instructions,
            include_all_shots=include_all_shots,
        )
        # TODO: workaround for avoiding the costly serialization which stalls the event loop for large objects.
        #   Packing as JSON string makes it opaque to the serializer.
        return json.dumps(asdict(result))

    async def get_hardware_instructions(
        self,
        device_id: str,
        job_id: int | None = None,
        index: int | None = None,
    ) -> str | None:
        """Return stored hardware instructions (the serialized sequence JSON).

        Used by the sequence visualizer to display the pulse sequence of a
        specific data point, a job, or the most recent experiment run.

        Args:
            device_id: Identifier of the device for which to get the hardware instructions.
            job_id: Job to read from. Defaults to the most recent job with
                stored hardware instructions.
            index: Data point index within the job. Defaults to the last
                stored entry.

        Returns:
            The serialized hardware instructions, or None when nothing is
            stored for the requested scope.
        """
        return await asyncio.to_thread(
            ExperimentDataRepository.get_hardware_instructions,
            job_id=job_id,
            index=index,
            device_id=device_id,
        )

    async def run_fit(
        self,
        job_id: int,
        device_id: str,
        result_channel: str,
        func_type: str,
        x_range: list[float] | None = None,
        init: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Run a curve fit on a result channel of a finished job.

        Args:
            job_id: Job identifier.
            device_id: ID of the device whose readout data should be fitted.
            result_channel: Name of the result channel to fit.
            func_type: Fit model name (e.g. "lorentzian").
            x_range: Optional [min, max] to restrict fit domain.
            init: Optional initial parameter overrides.

        Returns:
            Serialised FitResult dict.
        """
        fit_result = await asyncio.to_thread(
            _run_job_fit,
            job_id=job_id,
            device_id=device_id,
            result_channel=result_channel,
            func_type=func_type,
            x_range=x_range,
            init=init,
        )

        if fit_result.success:
            await asyncio.to_thread(
                write_fit_result_by_job_id,
                job_id=job_id,
                fit_results=[(device_id, fit_result)],
            )

        result_dict = asdict(fit_result)
        emit_queue.put(
            {
                "event": f"experiment_fit_{job_id}",
                "data": {"device_id": device_id, "fit_data": result_dict},
            }
        )
        return result_dict

    async def delete_fit(
        self,
        job_id: int,
        result_channel: str,
        device_id: str,
    ) -> None:
        """Delete a fit result for a result channel.

        Args:
            job_id: Job identifier.
            device_id: Device for which to delete the channel.
            result_channel: Name of the result channel whose fit to remove.
        """
        await asyncio.to_thread(
            delete_fit_result_by_job_id,
            job_id=job_id,
            device_id=device_id,
            result_channel=result_channel,
        )
        emit_queue.put(
            {
                "event": f"experiment_fit_{job_id}",
                "data": {
                    "result_channel": result_channel,
                    "deleted": True,
                    "device_id": device_id,
                },
            }
        )

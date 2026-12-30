"""Resolve one-dimensional fit inputs against the submitted scan plan."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from icon.server.data_access.repositories.job_repository import JobRepository

if TYPE_CHECKING:
    import numpy.typing as npt

    from icon.server.data_access.experiment_data import ExperimentData
    from icon.server.data_access.models.sqlite.scan_parameter import ScanParameter


class FitInputError(ValueError):
    """The job does not provide an unambiguous set of fit inputs."""


def _recorded_keys(parameter: ScanParameter) -> set[str]:
    # The HDF5 column can use the bare variable ID or the device-qualified ID.
    return {parameter.variable_id, parameter.unique_id()} - {"timestamp"}


@dataclass(frozen=True)
class FitScanAxis:
    variable_id: str
    keys: set[str]
    other_keys: set[str]

    @classmethod
    def for_job(cls, job_id: int) -> FitScanAxis:
        plan = JobRepository.get_job_scan_parameter_plan(job_id=job_id)
        axes = [
            (parameter, realtime) for parameter, realtime, is_axis in plan if is_axis
        ]
        if len(axes) != 1 or axes[0][1]:
            raise FitInputError("Fitting requires exactly one non-realtime scan axis.")

        axis, _ = axes[0]
        other_keys = {
            key
            for parameter, realtime, is_axis in plan
            if not (realtime or is_axis)
            for key in _recorded_keys(parameter)
        }
        return cls(axis.variable_id, _recorded_keys(axis), other_keys)

    def recorded_values(self, data: ExperimentData) -> dict[int, str | float]:
        present = self.keys & data.scan_parameters.keys()
        if not present:
            raise FitInputError(
                f"No recorded values for scan axis {self.variable_id!r}."
            )
        unambiguous = present - self.other_keys
        if len(unambiguous) != 1:
            raise FitInputError(
                f"Ambiguous recorded values for scan axis {self.variable_id!r}."
            )
        return data.scan_parameters[unambiguous.pop()]


def aligned_fit_data(
    data: ExperimentData,
    scan_values: dict[int, str | float],
    device_id: str,
    result_channel: str,
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    channel_values = next(
        (
            d.readouts.result_channels.get(result_channel, {})
            for d in data.device_data
            if d.device_id == device_id
        ),
        {},
    )
    indices = sorted(scan_values.keys() & channel_values.keys())
    if not indices:
        raise FitInputError(
            f"No aligned scan values and readouts for {result_channel!r}."
        )

    try:
        x = np.array([scan_values[i] for i in indices], dtype=np.float64)
        y = np.array([channel_values[i] for i in indices], dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise FitInputError(
            "Fitting requires numeric scan values and readouts."
        ) from exc
    return x, y

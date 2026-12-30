from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
import sqlalchemy
import sqlalchemy.orm

from icon.server.api import experiment_data_controller
from icon.server.api.experiment_data_controller import ExperimentDataController
from icon.server.data_access.experiment_data import (
    ExperimentData,
    ExperimentDeviceData,
    FitResult,
    ReadoutSequences,
)
from icon.server.data_access.models.enums import JobStatus
from icon.server.data_access.models.sqlite import Device, ExperimentSource, Job
from icon.server.data_access.models.sqlite.scan_parameter import ScanParameter
from icon.server.data_access.repositories.job_repository import JobRepository
from icon.server.data_access.sqlalchemy_dict_encoder import SQLAlchemyDictEncoder
from icon.server.fitting import auto_fit

if TYPE_CHECKING:
    from icon.server.data_access.experiment_data import DatabaseValueType


def _param(
    variable_id: str,
    values: list[DatabaseValueType],
    *,
    device: Device | None = None,
    realtime: bool = False,
) -> ScanParameter:
    return ScanParameter(
        name=f"Display name for {variable_id}",
        variable_id=variable_id,
        scan_values=values,
        device=device,
        realtime=realtime,
    )


def _seed_job(database: sqlalchemy.Engine, parameters: list[ScanParameter]) -> int:
    with sqlalchemy.orm.Session(database) as session:
        job = Job(
            experiment_source=ExperimentSource(experiment_id="example.scan"),
            status=JobStatus.PROCESSED,
            scan_parameters=parameters,
        )
        session.add(job)
        session.commit()
        return job.id


@pytest.mark.parametrize(
    ("parameter_values", "realtime_points", "num_axes"),
    [
        ([], None, 0),
        ([[3.0], ["fixed"]], None, 0),
        ([[3.0], [1.0, 1.0]], None, 1),
        ([[]], None, 1),
        ([[float("nan")], [float("-inf"), float("inf")]], None, 1),
        ([[3.0]], 0, 1),
        ([[3.0], [1.0, 2.0]], 1, 2),
    ],
)
def test_job_list_counts_slots_in_the_submitted_plan(
    database: sqlalchemy.Engine,
    parameter_values: list[list[DatabaseValueType]],
    realtime_points: int | None,
    num_axes: int,
) -> None:
    parameters = [_param(f"p{i}", values) for i, values in enumerate(parameter_values)]
    if realtime_points is not None:
        parameters.append(_param("Real Time", [1] * realtime_points, realtime=True))
    job_id = _seed_job(database, parameters)

    (item,) = JobRepository.get_job_list(statuses=[JobStatus.PROCESSED])
    assert item["num_scan_parameters"] == len(parameters)
    assert item["num_scan_axes"] == num_axes
    job = JobRepository.get_job_by_id(job_id=job_id, load_scan_parameters=True)
    assert any(p.realtime for p in job.scan_parameters) == (realtime_points is not None)


def _data_with_scan_column(
    recorded_key: str, fixed_key: str = "fixed"
) -> ExperimentData:
    # Deliberately sparse and out of insertion order. Unpaired samples on either
    # side would corrupt the result if data were paired by array position.
    x = {17: 2.0, 6: -2.0, 10: -1.0, 15: 1.0, 13: 0.0, 21: 50.0}
    y = {i: 2 * x[i] ** 2 - 3 * x[i] + 1 for i in (10, 15, 13, 6, 17)}
    y[24] = 9000.0
    return ExperimentData(
        scan_parameters={
            fixed_key: dict.fromkeys(x, 999.0),
            recorded_key: dict(x),
        },
        device_data=[
            ExperimentDeviceData(
                device_id="reader",
                readouts=ReadoutSequences(result_channels={"result": y}),
            )
        ],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("recorded_key", "fixed_key", "device_scan", "legacy_ordinary_flags"),
    [
        ("drive", "fixed", False, True),
        ("drive", "fixed", True, False),
        ("Device(source) drive", "drive", True, False),
    ],
)
async def test_manual_fit_uses_recorded_axis_after_fixed_setting(
    database: sqlalchemy.Engine,
    monkeypatch: pytest.MonkeyPatch,
    recorded_key: str,
    fixed_key: str,
    *,
    device_scan: bool,
    legacy_ordinary_flags: bool,
) -> None:
    device = Device(name="source", url="http://localhost:8001") if device_scan else None
    job_id = _seed_job(
        database,
        [_param(fixed_key, [999.0]), _param("drive", [100, 200, 300], device=device)],
    )
    if legacy_ordinary_flags:
        # Migration fc9af856df20 used a quoted text default for ordinary scans.
        with database.begin() as connection:
            connection.execute(
                sqlalchemy.text("UPDATE scan_parameters SET realtime = 'False'")
            )
    (item,) = JobRepository.get_job_list()
    assert item["num_scan_axes"] == 1
    job = JobRepository.get_job_by_id(job_id=job_id, load_scan_parameters=True)
    details = SQLAlchemyDictEncoder.encode(job)
    assert all(p["realtime"] is False for p in details["scan_parameters"])

    data = _data_with_scan_column(recorded_key, fixed_key)
    monkeypatch.setattr(
        experiment_data_controller.ExperimentDataRepository,
        "get_experiment_data_by_job_id",
        MagicMock(return_value=data),
    )
    persist = MagicMock()
    monkeypatch.setattr(
        experiment_data_controller, "write_fit_result_by_job_id", persist
    )
    monkeypatch.setattr(experiment_data_controller, "emit_queue", MagicMock())

    result = await ExperimentDataController().run_fit(
        job_id, "reader", "result", "poly2"
    )

    assert result["success"]
    assert result["result"]["a"] == pytest.approx(2.0)
    assert result["result"]["b"] == pytest.approx(-3.0)
    assert result["fit_curve"]["x"][0] == pytest.approx(-2.0)
    assert result["fit_curve"]["x"][-1] == pytest.approx(2.0)
    persist.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("no_axis", "exactly one non-realtime scan axis"),
        ("partial_2d", "exactly one non-realtime scan axis"),
        ("realtime", "exactly one non-realtime scan axis"),
        ("missing_column", "No recorded values"),
        ("ambiguous_column", "Ambiguous recorded values"),
        ("missing_channel", "No aligned scan values"),
    ],
)
async def test_manual_fit_rejects_unsupported_or_unavailable_input(
    database: sqlalchemy.Engine,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    message: str,
) -> None:
    device = Device(name="source", url="http://localhost:8001")
    parameters = {
        "no_axis": [_param("fixed", [999.0])],
        "partial_2d": [_param("fixed", [1.0, 2.0]), _param("drive", [1.0, 2.0])],
        "realtime": [_param("Real Time", [1], realtime=True)],
        "missing_column": [_param("another_axis", [1.0, 2.0])],
        "ambiguous_column": [
            _param("drive", [999.0]),
            _param("drive", [1.0, 2.0], device=device),
        ],
        "missing_channel": [_param("drive", [1.0, 2.0])],
    }
    job_id = _seed_job(database, parameters[mode])
    monkeypatch.setattr(
        experiment_data_controller.ExperimentDataRepository,
        "get_experiment_data_by_job_id",
        MagicMock(return_value=_data_with_scan_column("drive")),
    )
    persist = MagicMock()
    monkeypatch.setattr(
        experiment_data_controller, "write_fit_result_by_job_id", persist
    )
    monkeypatch.setattr(experiment_data_controller, "emit_queue", MagicMock())
    run_curve_fit = MagicMock()
    monkeypatch.setattr(experiment_data_controller, "run_curve_fit", run_curve_fit)

    channel = "missing" if mode == "missing_channel" else "result"
    result = await ExperimentDataController().run_fit(
        job_id, "reader", channel, "poly2"
    )

    assert not result["success"]
    assert message in result["message"]
    run_curve_fit.assert_not_called()
    persist.assert_not_called()


@pytest.mark.parametrize("planned_first_values", [[999.0], [999.0, 1000.0]])
def test_auto_fit_uses_same_plan_for_axis_selection(
    database: sqlalchemy.Engine,
    monkeypatch: pytest.MonkeyPatch,
    planned_first_values: list[DatabaseValueType],
) -> None:
    job_id = _seed_job(
        database,
        [_param("fixed", planned_first_values), _param("drive", [100, 200, 300])],
    )
    previous = FitResult(
        func_type="poly2",
        result_channel="result",
        x_range=None,
        init={},
        result={},
        goodness={},
        success=True,
        message="Fit converged",
    )
    monkeypatch.setattr(
        auto_fit, "_find_previous_job_with_fit", MagicMock(return_value=99)
    )
    monkeypatch.setattr(
        auto_fit,
        "get_fit_results_by_job_id",
        MagicMock(return_value={"reader": {"result": previous}}),
    )
    read_data = MagicMock(return_value=_data_with_scan_column("drive"))
    monkeypatch.setattr(
        auto_fit.ExperimentDataRepository, "get_experiment_data_by_job_id", read_data
    )
    persist = MagicMock()
    monkeypatch.setattr(auto_fit, "write_fit_result_by_job_id", persist)
    monkeypatch.setattr(auto_fit, "emit_queue", MagicMock())

    auto_fit.try_auto_fit(job_id, experiment_source_id=1)

    if len(planned_first_values) == 1:
        persist.assert_called_once()
        [(device_id, fit)] = persist.call_args.kwargs["fit_results"]
        assert device_id == "reader"
        assert fit.result["a"] == pytest.approx(2.0)
    else:
        read_data.assert_not_called()
        persist.assert_not_called()

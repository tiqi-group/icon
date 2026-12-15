from __future__ import annotations

import logging
import warnings

import numpy as np
import numpy.typing as npt
from scipy.optimize import (  # type: ignore[import-untyped]
    OptimizeWarning,
    curve_fit,
)

from icon.server.data_access.experiment_data import FitResult
from icon.server.fitting.models import FIT_MODELS, FitFunctionType

logger = logging.getLogger(__name__)

_EXPECTED_RANGE_LEN = 2
_MAX_FIT_EVALS = 10000


_FIT_CURVE_POINTS = 200

# Factor from a frequency in 1 / unit to kHz. The micro sign and the Greek mu are
# different characters, both are in use.
_KHZ_PER_INVERSE_UNIT = {
    "s": 1e-3,
    "ms": 1.0,
    "us": 1e3,
    "\u00b5s": 1e3,
    "\u03bcs": 1e3,
    "ns": 1e6,
}


def _filter_valid(
    x: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    mask = np.isfinite(x) & np.isfinite(y)
    return x[mask], y[mask]


def _compute_goodness(
    y: npt.NDArray[np.float64],
    y_fit: npt.NDArray[np.float64],
    n_params: int,
) -> dict[str, float]:
    n = len(y)
    ss_res = float(np.sum((y - y_fit) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))

    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0

    dof = n - n_params
    chi2_red = ss_res / dof if dof > 0 else float("inf")

    log_term = float(n * np.log(ss_res / n)) if ss_res > 0 and n > 0 else 0.0
    aic = log_term + 2.0 * n_params
    bic = log_term + n_params * float(np.log(n)) if n > 0 else 0.0

    return {"r2": r2, "chi2_red": chi2_red, "aic": aic, "bic": bic}


def _make_error(
    result_channel: str,
    func_type: str,
    x_range: list[float] | None,
    init: dict[str, float],
    message: str,
) -> FitResult:
    return FitResult(
        result_channel=result_channel,
        func_type=func_type,
        x_range=x_range,
        init=init,
        result={},
        goodness={},
        success=False,
        message=message,
    )


def _apply_range(
    x: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
    x_range: list[float] | None,
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    if x_range is not None and len(x_range) == _EXPECTED_RANGE_LEN:
        mask = (x >= x_range[0]) & (x <= x_range[1])
        return x[mask], y[mask]
    return x, y


def _khz_to_omega(init: dict[str, float], to_khz: float | None) -> dict[str, float]:
    """Replace an initial value given as `f_kHz` by the fitted parameter `omega`."""
    if "f_kHz" not in init:
        return init
    if to_khz is None:
        raise ValueError(
            "An initial value in kHz needs a scan parameter with a unit of time"
        )
    init = dict(init)
    init["omega"] = 2.0 * np.pi * init.pop("f_kHz") / to_khz
    return init


def _report_frequency(values: dict[str, float], to_khz: float | None) -> None:
    """Keep only one of omega, f and f_kHz, which differ by constant factors.

    The frequency is in kHz if the unit of x is a time, otherwise f in 1 / x.
    """
    values.pop("omega", None)
    if to_khz is not None and "f" in values:
        values["f_kHz"] = abs(values.pop("f")) * to_khz


def run_curve_fit(  # noqa: C901
    x: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
    result_channel: str,
    func_type: FitFunctionType,
    x_range: list[float] | None = None,
    init: dict[str, float] | None = None,
    x_unit: str | None = None,
) -> FitResult:
    """Run a curve fit on the given data.

    Args:
        x: Scan parameter values.
        y: Result channel values.
        result_channel: Name of the result channel, stored in the result.
        func_type: Fit model name.
        x_range: Optional [min, max] to restrict the fit to.
        init: Optional initial parameter overrides. The frequency of an oscillation
            can be given as `f_kHz` if x_unit is a unit of time.
        x_unit: Unit of x. If it is a unit of time, the frequency of an oscillation is
            reported in kHz, as `f_kHz`, otherwise as `f` in 1 / x.
    """
    if func_type not in FIT_MODELS:
        return _make_error(
            result_channel,
            func_type,
            x_range,
            init or {},
            f"Unknown fit function: {func_type}",
        )

    model = FIT_MODELS[func_type]
    x, y = _apply_range(x, y, x_range)
    x, y = _filter_valid(x, y)

    min_points = len(model.param_names) + 1
    if len(x) < min_points:
        return _make_error(
            result_channel,
            func_type,
            x_range,
            init or {},
            f"Insufficient data points: {len(x)} (need at least {min_points})",
        )

    # Build initial guess: merge user overrides on top of auto-guess
    p0 = list(model.guess(x, y))
    to_khz = _KHZ_PER_INVERSE_UNIT.get((x_unit or "").strip())
    if init:
        try:
            init = _khz_to_omega(init, to_khz)
        except ValueError as exc:
            return _make_error(result_channel, func_type, x_range, init, str(exc))
        for i, name in enumerate(model.param_names):
            if name in init:
                p0[i] = init[name]

    init_dict = dict(zip(model.param_names, p0, strict=True))

    try:
        with warnings.catch_warnings():
            # Warns when the covariance can't be estimated. It is then inf and the
            # errors are left out.
            warnings.simplefilter("ignore", OptimizeWarning)
            popt, pcov = curve_fit(model.func, x, y, p0=p0, maxfev=_MAX_FIT_EVALS)
    except (RuntimeError, ValueError) as exc:
        return _make_error(
            result_channel,
            func_type,
            x_range,
            init_dict,
            str(exc),
        )

    result_dict = dict(zip(model.param_names, (float(v) for v in popt), strict=True))
    with np.errstate(invalid="ignore"):
        errors = dict(zip(model.param_names, np.sqrt(np.diag(pcov)), strict=True))

    if model.derived_params:
        with np.errstate(invalid="ignore"):
            derived_values, derived_errors = model.derived_params(popt, pcov, x)
        result_dict.update(derived_values)
        errors.update(derived_errors)

    _report_frequency(result_dict, to_khz)
    _report_frequency(errors, to_khz)

    y_fit = model.func(x, *popt)
    goodness = _compute_goodness(y, y_fit, len(model.param_names))

    # Generate smooth fit curve for plotting
    x_min, x_max = float(x.min()), float(x.max())
    step = (x_max - x_min) / (_FIT_CURVE_POINTS - 1)
    curve_x = [x_min + i * step for i in range(_FIT_CURVE_POINTS)]
    curve_y = model.func(np.array(curve_x), *popt).tolist()
    fit_curve = {"x": curve_x, "y": curve_y}

    return FitResult(
        result_channel=result_channel,
        func_type=func_type,
        x_range=x_range,
        init=init_dict,
        result=result_dict,
        goodness=goodness,
        success=True,
        message="Fit converged",
        fit_curve=fit_curve,
        x_unit=x_unit,
        errors={name: float(e) for name, e in errors.items() if np.isfinite(e)},
    )

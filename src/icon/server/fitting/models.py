from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from collections.abc import Callable

    DerivedParamsFunc = Callable[
        [npt.NDArray[np.float64], npt.NDArray[np.float64], npt.NDArray[np.float64]],
        tuple[dict[str, float], dict[str, float]],
    ]


FitFunctionType = Literal[
    "gaussian",
    "lorentzian",
    "poly2",
    "harmonic",
    "damped_harmonic",
    "sinc2",
]

_MIN_FWHM_POINTS = 2


@dataclass(frozen=True)
class FitModel:
    """Definition of a curve-fitting model."""

    func: Callable[..., npt.NDArray[np.float64]]
    param_names: list[str]
    default_update_param: str
    guess: Callable[[npt.NDArray[np.float64], npt.NDArray[np.float64]], list[float]]
    derived_params: DerivedParamsFunc | None = None
    """Quantities computed from the fit, e.g. the vertex of a parabola.

    Called with the fitted parameters, their covariance matrix and the fitted x values.
    Returns the derived values and their 1-sigma errors, by name.
    """


def _lorentzian(
    x: npt.NDArray[np.float64],
    y0: float,
    a: float,
    x0: float,
    gamma: float,
) -> npt.NDArray[np.float64]:
    return np.asarray(y0 + a / (1.0 + ((x - x0) / gamma) ** 2))


def _lorentzian_guess(
    x: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
) -> list[float]:
    n = len(y)
    n10 = max(1, n // 10)
    sorted_y = np.sort(y)
    baseline = float(np.median(np.concatenate([sorted_y[:n10], sorted_y[-n10:]])))

    peak_idx = int(np.argmax(np.abs(y - baseline)))
    a = float(y[peak_idx] - baseline)
    x0 = float(x[peak_idx])

    above = np.where(np.abs(y - baseline) >= np.abs(a) / 2.0)[0]
    if len(above) >= _MIN_FWHM_POINTS:
        gamma = float(abs(x[above[-1]] - x[above[0]])) / 2.0
    else:
        gamma = float(abs(x[-1] - x[0])) / 4.0

    gamma = max(gamma, 1e-12)
    return [baseline, a, x0, gamma]


def _gaussian(
    x: npt.NDArray[np.float64],
    y0: float,
    a: float,
    x0: float,
    sigma: float,
) -> npt.NDArray[np.float64]:
    return np.asarray(y0 + a * np.exp(-((x - x0) ** 2) / (2.0 * sigma**2)))


def _gaussian_guess(
    x: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
) -> list[float]:
    n = len(y)
    n20 = max(1, n // 5)
    baseline = float(np.mean(np.sort(y)[:n20]))

    peak_idx = int(np.argmax(np.abs(y - baseline)))
    a = float(y[peak_idx] - baseline)
    x0 = float(x[peak_idx])

    half_max = np.abs(a) / 2.0
    above = np.where(np.abs(y - baseline) >= half_max)[0]
    if len(above) >= _MIN_FWHM_POINTS:
        fwhm = float(abs(x[above[-1]] - x[above[0]]))
        sigma = fwhm / (2.0 * np.sqrt(2.0 * np.log(2.0)))
    else:
        sigma = float(abs(x[-1] - x[0])) / 10.0

    sigma = max(sigma, 1e-12)
    return [baseline, a, x0, sigma]


def _poly2(
    x: npt.NDArray[np.float64],
    a: float,
    b: float,
    c: float,
) -> npt.NDArray[np.float64]:
    return np.asarray(a * x**2 + b * x + c)


def _poly2_guess(
    x: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
) -> list[float]:
    coeffs = np.polyfit(x, y, 2)
    return coeffs.tolist()


def _harmonic(
    x: npt.NDArray[np.float64],
    y0: float,
    a: float,
    omega: float,
    phi: float,
) -> npt.NDArray[np.float64]:
    return np.asarray(y0 + a * np.cos(omega * x + phi))


_MIN_FFT_POINTS = 3


def _harmonic_guess(
    x: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
) -> list[float]:
    y0 = float(np.mean(y))
    a = float(np.max(y) - np.min(y)) / 2.0
    n = len(y)
    if n >= _MIN_FFT_POINTS:
        dx = float(np.mean(np.diff(x)))
        fft_vals = np.abs(np.fft.rfft(y - y0))
        fft_vals[0] = 0
        if len(fft_vals) > 1:
            peak_freq_idx = int(np.argmax(fft_vals))
            freq = peak_freq_idx / (n * dx) if dx > 0 else 1.0
            omega = 2.0 * np.pi * freq
        else:
            omega = 1.0
    else:
        omega = 1.0
    phi = 0.0
    return [y0, a, omega, phi]


def _damped_harmonic(
    x: npt.NDArray[np.float64],
    y0: float,
    a: float,
    k: float,
    omega: float,
    phi: float,
) -> npt.NDArray[np.float64]:
    return np.asarray(y0 + np.exp(k * x) * a * np.cos(omega * x + phi))


def _damped_harmonic_guess(
    x: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
) -> list[float]:
    hg = _harmonic_guess(x, y)
    return [hg[0], hg[1], 0.0, hg[2], hg[3]]


# Full width at half maximum of sinc(u)^2, in units of its first zero.
_SINC2_FWHM = 0.8859
_EDGE_FRACTION = 10


def _sinc2(
    x: npt.NDArray[np.float64],
    y0: float,
    a: float,
    x0: float,
    w: float,
) -> npt.NDArray[np.float64]:
    """Sinc squared with its first zeros at x0 - w and x0 + w."""
    return np.asarray(y0 + a * np.sinc((x - x0) / w) ** 2)


def _sinc2_guess(
    x: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
) -> list[float]:
    order = np.argsort(x)
    xs, ys = x[order], y[order]
    n_edge = max(1, len(ys) // _EDGE_FRACTION)
    baseline = float(np.mean(np.concatenate([ys[:n_edge], ys[-n_edge:]])))

    deviation = np.abs(ys - baseline)
    peak_idx = int(np.argmax(deviation))
    a = float(ys[peak_idx] - baseline)

    # Only the region connected to the peak, so that noise elsewhere doesn't count
    above = deviation >= abs(a) / 2.0
    left = right = peak_idx
    while left > 0 and above[left - 1]:
        left -= 1
    while right < len(ys) - 1 and above[right + 1]:
        right += 1
    spacing = float(xs[-1] - xs[0]) / max(len(xs) - 1, 1)
    w = (float(xs[right] - xs[left]) + spacing) / _SINC2_FWHM
    return [baseline, a, float(xs[peak_idx]), max(w, 1e-12)]


def _propagate(
    jac: npt.NDArray[np.float64],
    pcov: npt.NDArray[np.float64],
) -> float:
    """1-sigma error of a function of the fit parameters, from its gradient `jac`."""
    return float(np.sqrt(jac @ pcov @ jac))


def _poly2_derived(
    popt: npt.NDArray[np.float64],
    pcov: npt.NDArray[np.float64],
    x: npt.NDArray[np.float64],  # noqa: ARG001
) -> tuple[dict[str, float], dict[str, float]]:
    a, b, _ = popt
    if a == 0:
        return {}, {}
    jac = np.array([b / (2.0 * a**2), -1.0 / (2.0 * a), 0.0])
    return {"vertex": float(-b / (2.0 * a))}, {"vertex": _propagate(jac, pcov)}


# An extremum this many standard errors before the start of the data still counts as
# the first one, so that noise doesn't push one sitting at the edge a period away.
_EXTREMUM_EDGE_SIGMAS = 3.0


def _list_extrema(
    kind: str,
    x_first: float,
    period: float,
    x: npt.NDArray[np.float64],
) -> dict[str, float]:
    """Extrema from x_first to the end of the data, as `x_<kind>_1`, `x_<kind>_2`, ..."""
    x_start, x_end = float(np.min(x)), float(np.max(x))
    # Faster oscillations than one extremum per point are not resolved by the data,
    # e.g. after a bad fit, and could have any number of extrema.
    if 2.0 * (x_end - x_start) / period > len(x):
        return {}
    # The tolerance keeps an extremum exactly at the end of the data
    n = int(np.floor((x_end - x_first) / period + 1e-9)) + 1
    return {f"x_{kind}_{i + 1}": float(x_first + i * period) for i in range(n)}


def _oscillation_derived(
    *,
    omega_index: int,
    phi_index: int,
    k_index: int | None = None,
) -> DerivedParamsFunc:
    """Frequency and all maxima / minima of y0 + exp(k x) a cos(omega x + phi).

    `x_first_max` and `x_first_min` are the first extrema at or after the start of
    the fitted data. `x_max_1`, `x_max_2`, ... and `x_min_1`, `x_min_2`, ... are all
    the extrema from there to the end of the fitted data.

    Extrema are the stationary points theta = atan2(k, omega) (mod pi) of the phase
    theta = omega x + phi, and maxima where a cos(theta) > 0.
    """

    def derived(
        popt: npt.NDArray[np.float64],
        pcov: npt.NDArray[np.float64],
        x: npt.NDArray[np.float64],
    ) -> tuple[dict[str, float], dict[str, float]]:
        a, omega, phi = popt[1], popt[omega_index], popt[phi_index]
        k = popt[k_index] if k_index is not None else 0.0

        jac = np.zeros(len(popt))
        jac[omega_index] = 1.0 / (2.0 * np.pi)
        values = {"f": float(omega / (2.0 * np.pi))}
        errors = {"f": _propagate(jac, pcov)}
        if omega == 0 or a == 0 or len(x) == 0:
            return values, errors

        r2 = omega**2 + k**2
        theta_stationary = float(np.arctan2(k, omega))
        theta_max = theta_stationary + (
            0.0 if a * np.cos(theta_stationary) > 0 else np.pi
        )
        period = 2.0 * np.pi / abs(omega)
        x_start = float(np.min(x))

        def error(x_ext: float) -> float:
            jac = np.zeros(len(popt))
            jac[phi_index] = -1.0 / omega
            jac[omega_index] = -(k / r2 + x_ext) / omega
            if k_index is not None:
                jac[k_index] = 1.0 / r2
            return _propagate(jac, pcov)

        all_values: dict[str, float] = {}
        all_errors: dict[str, float] = {}
        for kind, theta in (("max", theta_max), ("min", theta_max + np.pi)):
            any_ext = (theta - phi) / omega
            x_ext = any_ext + period * np.ceil((x_start - any_ext) / period)
            previous = x_ext - period
            previous_error = error(previous)
            if (
                np.isfinite(previous_error)
                and previous + _EXTREMUM_EDGE_SIGMAS * previous_error >= x_start
            ):
                x_ext = previous
            values[f"x_first_{kind}"] = float(x_ext)
            errors[f"x_first_{kind}"] = error(x_ext)

            listed = _list_extrema(kind, float(x_ext), period, x)
            all_values.update(listed)
            all_errors.update({name: error(x_i) for name, x_i in listed.items()})
        return values | all_values, errors | all_errors

    return derived


# Adding a new fit model
# ----------------------
# 1. Define _my_model(x, p1, p2, ...) -> NDArray  (the model function).
# 2. Define _my_model_guess(x, y) -> list[float]  (initial parameter estimator).
# 3. (Optional) Define _my_model_derived(popt, pcov, x) -> (values, errors)  if the
#    model has useful derived quantities (e.g. vertex from quadratic coefficients),
#    see FitModel.derived_params. _propagate gives the error from the gradient.
# 4. Add the name to FitFunctionType and an entry to FIT_MODELS below. The
#    param_names order must match the function signature. default_update_param is the fitted value pre-filled
#    in the "Update Parameter" UI (can be a derived param name).
# 5. Add the model name to FIT_TYPES, FIT_PARAM_NAMES, and
#    FIT_DEFAULT_UPDATE_PARAM in frontend/icon/src/utils/fitFunctions.ts.
# 6. Add tests in tests/server/fitting/.

FIT_MODELS: dict[str, FitModel] = {
    "lorentzian": FitModel(
        func=_lorentzian,
        param_names=["y0", "a", "x0", "gamma"],
        default_update_param="x0",
        guess=_lorentzian_guess,
    ),
    "gaussian": FitModel(
        func=_gaussian,
        param_names=["y0", "a", "x0", "sigma"],
        default_update_param="x0",
        guess=_gaussian_guess,
    ),
    "poly2": FitModel(
        func=_poly2,
        param_names=["a", "b", "c"],
        default_update_param="vertex",
        guess=_poly2_guess,
        derived_params=_poly2_derived,
    ),
    "harmonic": FitModel(
        func=_harmonic,
        param_names=["y0", "a", "omega", "phi"],
        default_update_param="f_kHz",
        guess=_harmonic_guess,
        derived_params=_oscillation_derived(omega_index=2, phi_index=3),
    ),
    "damped_harmonic": FitModel(
        func=_damped_harmonic,
        param_names=["y0", "a", "k", "omega", "phi"],
        default_update_param="f_kHz",
        guess=_damped_harmonic_guess,
        derived_params=_oscillation_derived(omega_index=3, phi_index=4, k_index=2),
    ),
    "sinc2": FitModel(
        func=_sinc2,
        param_names=["y0", "a", "x0", "w"],
        default_update_param="x0",
        guess=_sinc2_guess,
    ),
}

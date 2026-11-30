import numpy as np
import pytest

from icon.server.fitting.fit_runner import FitResult, run_curve_fit
from icon.server.fitting.models import FIT_MODELS


def _fit_flop(x_unit: str | None, f: float = 0.05) -> FitResult:
    x = np.linspace(0, 50, 101)
    y = 0.5 - 0.45 * np.cos(2 * np.pi * f * x)
    return run_curve_fit(x, y, "ch1", "harmonic", x_unit=x_unit)


class TestFrequencyInKHz:
    @pytest.mark.parametrize(
        ("x_unit", "expected"),
        [
            ("s", 0.05e-3),
            ("ms", 0.05),
            ("us", 50.0),
            ("µs", 50.0),
            ("μs", 50.0),
            ("ns", 50e3),
        ],
    )
    def test_time_units(self, x_unit: str, expected: float) -> None:
        result = _fit_flop(x_unit)
        assert result.result["f_kHz"] == pytest.approx(expected, rel=1e-3)
        assert "f_kHz" in result.errors
        for values in (result.result, result.errors):
            assert "f" not in values
            assert "omega" not in values
        assert result.x_unit == x_unit

    @pytest.mark.parametrize("x_unit", [None, "", "MHz"])
    def test_left_out_without_time_unit(self, x_unit: str | None) -> None:
        result = _fit_flop(x_unit).result
        assert "f_kHz" not in result
        assert "omega" not in result
        assert result["f"] == pytest.approx(0.05, rel=1e-3)

    @pytest.mark.parametrize("func_type", ["harmonic", "damped_harmonic"])
    def test_initial_value_in_khz(self, func_type: str) -> None:
        x = np.linspace(0, 50, 101)
        y = 0.5 - 0.45 * np.cos(2 * np.pi * 0.05 * x)
        init = {"f_kHz": 51.0}
        result = run_curve_fit(
            x,
            y,
            "ch1",
            func_type,  # type: ignore[arg-type]
            init=init,
            x_unit="us",
        )
        assert result.success
        assert result.init["omega"] == pytest.approx(2 * np.pi * 0.051)
        assert result.result["f_kHz"] == pytest.approx(50.0, rel=1e-3)
        assert init == {"f_kHz": 51.0}

    def test_initial_value_in_khz_needs_time_unit(self) -> None:
        x = np.linspace(0, 50, 101)
        result = run_curve_fit(x, np.cos(x), "ch1", "harmonic", init={"f_kHz": 1.0})
        assert not result.success
        assert "unit of time" in result.message


class TestAllExtrema:
    def test_listed_over_the_fitted_range(self) -> None:
        # Period 20 over 0..50: minima at 0, 20, 40 and maxima at 10, 30, 50
        result = _fit_flop(None).result
        for i, expected in enumerate((0.0, 20.0, 40.0), start=1):
            assert result[f"x_min_{i}"] == pytest.approx(expected, abs=0.05)
        for i, expected in enumerate((10.0, 30.0), start=1):
            assert result[f"x_max_{i}"] == pytest.approx(expected, abs=0.05)
        assert "x_min_4" not in result
        assert "x_max_4" not in result
        assert result["x_first_max"] == result["x_max_1"]
        assert result["x_first_min"] == result["x_min_1"]

    @pytest.mark.parametrize("k", [-0.1, 0.05])
    def test_damped_matches_brute_force(self, k: float) -> None:
        popt = [0.5, 0.45, k, 0.8, 1.0]
        x = np.linspace(0.0, 30.0, 60)
        model = FIT_MODELS["damped_harmonic"]
        values, errors = model.derived_params(  # type: ignore[misc]
            np.array(popt), np.zeros((5, 5)), x
        )
        xx = np.linspace(0.0, 30.0, 1_000_001)
        d = np.diff(model.func(xx, *popt))
        for kind, sign in (("max", 1), ("min", -1)):
            turning = (sign * d[:-1] > 0) & (sign * d[1:] <= 0)
            expected = xx[1:-1][turning]
            found = [v for n, v in values.items() if n.startswith(f"x_{kind}_")]
            np.testing.assert_allclose(found, expected, atol=1e-3)
        assert set(errors) == set(values)

    def test_not_listed_if_not_resolved(self) -> None:
        values, _ = FIT_MODELS["harmonic"].derived_params(  # type: ignore[misc]
            np.array([0.0, 1.0, 1e6, 0.0]), np.zeros((4, 4)), np.linspace(0, 10, 20)
        )
        assert "x_first_max" in values
        assert not any(n.startswith(("x_max_", "x_min_")) for n in values)


class TestSinc2:
    def test_zeros_and_peak(self) -> None:
        y = FIT_MODELS["sinc2"].func(np.array([3.0, 5.0, 7.0]), 0.1, 0.8, 5.0, 2.0)
        np.testing.assert_allclose(y, [0.1, 0.9, 0.1], atol=1e-12)

    @pytest.mark.parametrize("a", [0.9, -0.9, 0.3, -0.3])
    @pytest.mark.parametrize("scale", [1.0, 1e-3])
    def test_recovers_noisy_peaks_and_dips(self, a: float, scale: float) -> None:
        rng = np.random.default_rng(3)
        x = np.linspace(-10, 10, 81) * scale
        y0 = 0.5 - a / 2
        for _ in range(20):
            y = FIT_MODELS["sinc2"].func(x, y0, a, 1.0 * scale, 3.0 * scale)
            y = y + rng.normal(0, 0.04, x.size)
            result = run_curve_fit(x, y, "ch1", "sinc2")
            assert result.success
            assert result.result["x0"] == pytest.approx(scale, abs=0.6 * scale)
            assert result.result["a"] == pytest.approx(a, abs=0.15)
            assert result.result["w"] == pytest.approx(3 * scale, rel=0.35)

import numpy as np
import pandas as pd

import baselines

HOURS = pd.date_range("2025-01-01", periods=1500, freq="h", tz="UTC")


def sample():
    rng = np.random.default_rng(0)
    actual = pd.Series(rng.normal(50, 10, len(HOURS)), HOURS)
    noise = rng.normal(2, 3, (len(HOURS), 2))
    return pd.DataFrame(noise, HOURS, ["a", "b"]).add(actual, axis=0), actual


def test_prediction_ignores_actuals_not_known_at_issue_time():
    forecast, actual = sample()
    target = HOURS[1000]
    before = baselines.add_methods(forecast, actual).loc[target]
    changed = actual.copy()
    changed[changed.index > target - pd.Timedelta(hours=16)] += 100
    pd.testing.assert_series_equal(before, baselines.add_methods(forecast, changed).loc[target])


def test_prediction_does_use_the_newest_known_actual():
    forecast, actual = sample()
    target = HOURS[1000]
    before = baselines.add_methods(forecast, actual).loc[target, "a_fixed"]
    actual[target - pd.Timedelta(hours=16)] += 100
    assert baselines.add_methods(forecast, actual).loc[target, "a_fixed"] != before


def test_constant_bias_is_removed():
    _, actual = sample()
    out = baselines.add_methods(pd.DataFrame({"a": actual + 3}), actual)
    assert np.allclose(out["a_fixed"].dropna(), actual[out["a_fixed"].notna()])


def test_missing_model_gives_no_average():
    forecast, actual = sample()
    forecast.iloc[1000, 0] = np.nan
    assert np.isnan(baselines.add_methods(forecast, actual).iloc[1000]["average"])

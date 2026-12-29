import numpy as np
import pandas as pd
import pytest

import model
from config import ISSUE_HOURS, MODELS

HOURS = pd.date_range("2025-01-01", periods=1500, freq="h", tz="UTC", name="time")
TARGET = HOURS[1200]
SLOWEST_RUN_AGE, SLOWEST_PUBLISH = 24, 8.1  # hours; ECMWF, seen 2026-12-28


def data():
    rng = np.random.default_rng(1)
    actual = pd.Series(rng.normal(50, 10, len(HOURS)), HOURS)
    temp = pd.DataFrame({m: actual + rng.normal(1, 3, len(HOURS)) for m in MODELS})
    speed = pd.DataFrame(rng.uniform(0, 20, temp.shape), HOURS, temp.columns)
    direction = pd.DataFrame(rng.uniform(0, 360, temp.shape), HOURS, temp.columns)
    return temp, speed, direction, actual


def test_inputs_ignore_everything_unknown_at_issue_time():
    temp, speed, direction, actual = data()
    before = model.make_inputs("ORD", temp, speed, direction, actual).loc[TARGET]
    actual[actual.index > TARGET - pd.Timedelta(hours=ISSUE_HOURS + 1)] += 100
    for table in (temp, speed, direction):
        table[table.index > TARGET] += 100  # forecasts for later hours
    after = model.make_inputs("ORD", temp, speed, direction, actual).loc[TARGET]
    pd.testing.assert_series_equal(before, after)


def test_inputs_do_use_the_newest_known_actual():
    temp, speed, direction, actual = data()
    before = model.make_inputs("ORD", temp, speed, direction, actual).loc[TARGET]
    actual[TARGET - pd.Timedelta(hours=ISSUE_HOURS + 1)] += 100
    after = model.make_inputs("ORD", temp, speed, direction, actual).loc[TARGET]
    assert before["error_last_day"] != after["error_last_day"]


def test_slowest_model_run_is_public_at_issue_time():
    assert SLOWEST_RUN_AGE - SLOWEST_PUBLISH >= ISSUE_HOURS


@pytest.mark.parametrize("start,end", model.QUARTERS + [("2026-01-01", "2027-01-01")])
def test_training_stops_before_the_first_scored_forecast_is_issued(start, end):
    hours = pd.date_range("2024-06-01", "2026-06-01", freq="h", tz="UTC", name="time")
    index = pd.MultiIndex.from_product([hours, ["ORD"]], names=["time", "station"])
    train, scored = model.split(index, start, end)
    issued = hours[scored].min() - pd.Timedelta(hours=ISSUE_HOURS)
    assert hours[train].max() < issued


def test_one_missing_model_still_gives_inputs_but_too_few_does_not():
    temp, speed, direction, actual = data()
    temp.loc[TARGET, "nbm"] = np.nan
    assert model.make_inputs("ORD", temp, speed, direction, actual).loc[TARGET, "base"] > -100
    temp.loc[TARGET, list(MODELS)[:3]] = np.nan
    assert np.isnan(model.make_inputs("ORD", temp, speed, direction, actual).loc[TARGET, "base"])

"""Phase 2: score the simple methods our AI model has to beat.

Error = forecast minus actual, so a positive bias means "too warm".
2026 is left out on purpose; it is scored once, in Phase 3.

Usage: python baselines.py
"""
import pandas as pd

from config import CLEAN, ISSUE_HOURS, MODELS, OBS_DELAY_HOURS, START, TEST_START

BIAS_HOURS = 30 * 24
MIN_BIAS_HOURS = 15 * 24  # need at least half the window to trust a correction
SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer", 9: "fall", 10: "fall", 11: "fall"}


def recent_bias(forecast, actual):
    """Average error over the last 30 days that were known at issue time.

    Both inputs must have one row per hour with no skipped hours, because "16
    hours ago" is found by counting rows.
    """
    known = ISSUE_HOURS + OBS_DELAY_HOURS
    error = forecast.sub(actual, axis=0)
    return error.shift(known).rolling(BIAS_HOURS, min_periods=MIN_BIAS_HOURS).mean()


def add_methods(forecast, actual):
    """All baseline predictions for one station."""
    corrected = forecast - recent_bias(forecast, actual)
    out = forecast.copy()
    out["average"] = forecast.mean(axis=1, skipna=False)
    out = out.join(corrected.add_suffix("_fixed"))
    out["average_fixed"] = corrected.mean(axis=1, skipna=False)
    return out


def station_data():
    """For each station: temperature forecasts, wind speed, wind direction, actuals.

    Every table has one row per hour, with gaps left as missing values.
    """
    fc = pd.read_parquet(CLEAN / "forecasts.parquet")
    ob = pd.read_parquet(CLEAN / "observations.parquet")
    hours = pd.date_range(pd.Timestamp(START, tz="UTC"), fc["time"].max(), freq="h", name="time")
    for station, group in fc.groupby("station"):
        wide = group.pivot(index="time", columns="model").reindex(hours)
        actual = ob[ob["station"] == station].set_index("time")["actual"].reindex(hours)
        yield (station, *(wide[c][list(MODELS)] for c in ("temp_d1", "wind_speed_d1", "wind_dir_d1")), actual)


def load():
    """Predictions for every method, plus the actual, by time and station."""
    tables = []
    for station, forecast, _, _, actual in station_data():
        table = add_methods(forecast, actual)
        table["actual"], table["station"] = actual, station
        tables.append(table)
    return pd.concat(tables).set_index("station", append=True)


def score(table):
    """MAE and bias of every method."""
    error = table.drop(columns="actual").sub(table["actual"], axis=0)
    return pd.DataFrame({"MAE": error.abs().mean(), "bias": error.mean()})


def mae_by(table, group):
    return pd.DataFrame({name: score(part)["MAE"] for name, part in table.groupby(group)})


def main():
    pd.set_option("display.width", 200, "display.max_columns", 30)
    table = load()
    table = table[table.index.get_level_values("time") < pd.Timestamp(TEST_START, tz="UTC")]
    table = table.dropna()  # same hours for every method
    year = table.index.get_level_values("time").year

    early = table[year == 2024]
    first = early.index.get_level_values("time").min()
    print(f"Late 2024 (from {first:%Y-%m-%d}): {len(early):,} station-hours")
    print(score(early).sort_values("MAE").round(2))

    table = table[year == 2025]
    local = table.index.get_level_values("time").tz_convert("America/Chicago")
    print(f"\n2025, full year: {len(table):,} station-hours")
    print(score(table).sort_values("MAE").round(2))
    print("\n2025 MAE by station")
    print(mae_by(table, table.index.get_level_values("station")).round(2))
    print("\n2025 bias by station")
    print(pd.DataFrame({s: score(t)["bias"] for s, t in table.groupby("station")}).round(2))
    print("\n2025 MAE by season")
    print(mae_by(table, local.month.map(SEASONS))[["winter", "spring", "summer", "fall"]].round(2))
    hourly = mae_by(table, local.hour)
    print("\n2025 MAE by Chicago hour of day")
    print(hourly.T.rename_axis("hour").round(2).to_string())


if __name__ == "__main__":
    main()

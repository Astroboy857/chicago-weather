"""Phase 3: a gradient boosting model that combines the weather models.

It starts from the average of the bias-corrected models and learns how far off
that average is likely to be, given everything known 15 hours ahead.

Usage: python model.py tune     (uses 2024 and 2025 only, saves settings.json)
       python model.py test     (scores 2026 once, saves test_2026.json)
"""
import itertools
import json
import sys

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

import baselines
from config import ISSUE_HOURS, OBS_DELAY_HOURS, ROOT, TEST_START

KNOWN = ISSUE_HOURS + OBS_DELAY_HOURS  # newest usable actual, in hours before the target
SETTINGS = ROOT / "settings.json"
RESULT = ROOT / "test_2026.json"
MIN_MODELS = 3  # need at least this many forecasts to predict an hour
TREES = [100, 200, 400, 800]
GRID = [{"max_leaf_nodes": leaves, "min_samples_leaf": rows}
        for leaves, rows in itertools.product([7, 15, 31], [100, 400])]
FIXED = {"learning_rate": 0.03, "max_features": 0.5, "l2_regularization": 5.0,
         "early_stopping": False, "random_state": 0}


def make_inputs(station, temp, speed, direction, actual):
    """Everything the model may look at, one row per target hour."""
    error = temp.sub(actual, axis=0)
    known_error = error.shift(KNOWN)  # row T now holds the error from hour T-16
    bias = baselines.recent_bias(temp, actual)
    corrected = temp - bias
    base = corrected.mean(axis=1).where(corrected.notna().sum(axis=1) >= MIN_MODELS)

    x = pd.DataFrame({"base": base})
    x["spread"] = corrected.std(axis=1)
    x["spread_raw"] = temp.std(axis=1)
    x["trend_3h"] = base - base.shift(3)
    for name in temp:
        x[f"{name}_vs_base"] = corrected[name] - base
        x[f"{name}_bias_30d"] = bias[name]
        x[f"{name}_bias_7d"] = known_error[name].rolling(168, min_periods=84).mean()
    average_error = known_error.mean(axis=1) - bias.mean(axis=1)
    x["error_last_day"] = average_error.rolling(24, min_periods=12).mean()
    # Error at this same hour of day over the last two weeks. The newest such hour
    # that is already known is 24 hours before the target.
    raw_average_error = error.mean(axis=1)
    x["error_same_hour"] = pd.concat(
        [raw_average_error.shift(24 * d) for d in range(1, 15)], axis=1).mean(axis=1) - bias.mean(axis=1)

    # Wind as east-west and north-south parts, so 359 and 1 degrees are neighbours.
    # A positive wind_east means air coming off the lake.
    angle = np.deg2rad(direction)
    x["wind_east"] = (speed * np.sin(angle)).mean(axis=1)
    x["wind_north"] = (speed * np.cos(angle)).mean(axis=1)
    x["wind_speed"] = speed.mean(axis=1)

    local = x.index.tz_convert("America/Chicago")
    x["hour"], x["day_of_year"] = local.hour, local.day_of_year
    x["is_mdw"] = int(station == "MDW")
    return x


def load_inputs():
    """Model inputs and actuals by time and station."""
    tables = []
    for station, temp, speed, direction, actual in baselines.station_data():
        x = make_inputs(station, temp, speed, direction, actual)
        x["actual"], x["station"] = actual, station
        tables.append(x)
    table = pd.concat(tables).set_index("station", append=True)
    table = table.dropna(subset=["base", "actual"])
    return table.drop(columns="actual"), table["actual"]


def split(index, start, end):
    """Rows to train on and rows to score, for a scoring period [start, end).

    The first scored forecast is issued 15 hours before `start`, so training stops
    at the last actual known at that moment.
    """
    time = index.get_level_values("time")
    start, end = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC")
    return time <= start - pd.Timedelta(hours=KNOWN), (time >= start) & (time < end)


QUARTERS = [("2025-01-01", "2025-04-01"), ("2025-04-01", "2025-07-01"),
            ("2025-07-01", "2025-10-01"), ("2025-10-01", "2026-01-01")]


def fit(x, y, params, trees, quantile=None):
    """Learn the correction to `base`. Without a quantile, minimise MAE."""
    goal = {"loss": "absolute_error"} if quantile is None else {"loss": "quantile", "quantile": quantile}
    model = HistGradientBoostingRegressor(max_iter=trees, **goal, **params, **FIXED)
    return model.fit(x, y - x["base"])


def predict(models, x, widen):
    """Best guess with a likely range, in F."""
    out = pd.DataFrame({k: x["base"] + m.predict(x) for k, m in models.items()}, index=x.index)
    low = np.minimum(out["low"] - widen, out["ai"])
    high = np.maximum(out["high"] + widen, out["ai"])
    return out.assign(low=low, high=high)


def fit_all(x, y, params, trees):
    return {"ai": fit(x, y, params, trees), "low": fit(x, y, params, trees, 0.1),
            "high": fit(x, y, params, trees, 0.9)}


def tune():
    x, y = load_inputs()
    keep = x.index.get_level_values("time") < pd.Timestamp(TEST_START, tz="UTC")
    x, y = x[keep], y[keep]
    parts = [split(x.index, *q) for q in QUARTERS]

    rows = []
    for params in GRID:
        errors = {n: [] for n in TREES}
        for train, valid in parts:
            model = fit(x[train], y[train], params, max(TREES))
            for n, correction in enumerate(model.staged_predict(x[valid]), start=1):
                if n in TREES:
                    errors[n].append((x[valid]["base"] + correction - y[valid]).abs())
        rows += [{**params, "trees": n, "MAE": pd.concat(e).mean()} for n, e in errors.items()]
    grid = pd.DataFrame(rows).sort_values("MAE")
    print(grid.round(4).to_string(index=False))
    best = grid.iloc[0]
    params = {k: int(best[k]) for k in GRID[0]}
    trees = int(best["trees"])

    # Out-of-sample 2025 predictions: compare methods and calibrate the range.
    guesses = pd.concat([predict(fit_all(x[t], y[t], params, trees), x[v], 0) for t, v in parts])
    truth = y[guesses.index]
    inside = truth.between(guesses["low"], guesses["high"]).mean()
    miss = np.maximum(guesses["low"] - truth, truth - guesses["high"])
    widen = float(miss.quantile(0.8))
    print(f"\n2025 range coverage before calibration {inside:.1%}; widening each side by {widen:.2f} F")
    guesses["low"], guesses["high"] = guesses["low"] - widen, guesses["high"] + widen
    compare(guesses, "2025, step by step")
    SETTINGS.write_text(json.dumps({"params": params, "trees": trees, "widen": widen}, indent=2) + "\n")
    print(f"\nsaved {SETTINGS.name}")


def confidence_interval(gain, days=7, draws=5000):
    """95% interval for the average gain, resampling whole weeks.

    Nearby hours share the same weather, so treating them as independent would
    make us overconfident. Both stations stay together within each week.
    """
    time = gain.index.get_level_values("time")
    block = (time - time.min()).days // days
    weekly = gain.groupby(block).agg(["sum", "count"]).to_numpy()
    pick = np.random.default_rng(0).integers(0, len(weekly), (draws, len(weekly)))
    means = weekly[pick, 0].sum(axis=1) / weekly[pick, 1].sum(axis=1)
    return [float(v) for v in np.percentile(means, [2.5, 97.5])]


def compare(guesses, title):
    """Score the AI and every baseline on exactly the same hours."""
    table = baselines.load().join(guesses[["ai"]], how="inner").dropna()
    scores = baselines.score(table).sort_values("MAE")
    print(f"\n{title}: {len(table):,} station-hours\n{scores.round(3)}")
    miss = table.drop(columns="actual").sub(table["actual"], axis=0).abs()
    best = scores.index.drop("ai")[0]
    gain = miss[best] - miss["ai"]
    low, high = confidence_interval(gain)
    print(f"\nAI beats best baseline ({best}) by {gain.mean():.3f} F, 95% interval {low:.3f} to {high:.3f}")
    nbm = miss["nbm"] - miss["ai"]
    nlow, nhigh = confidence_interval(nbm)
    print(f"AI beats NBM by {nbm.mean():.3f} F, 95% interval {nlow:.3f} to {nhigh:.3f}")

    local = table.index.get_level_values("time").tz_convert("America/Chicago")
    show = ["ai", "average_fixed", "nbm"]
    print("\n", baselines.mae_by(table, table.index.get_level_values("station")).loc[show].round(3))
    print("\n", baselines.mae_by(table, local.month.map(baselines.SEASONS)).loc[show].round(3))
    print("\n", baselines.mae_by(table, local.month).loc[show].round(2).to_string())
    print("\n", baselines.mae_by(table, local.hour).loc[show].round(2).to_string())

    rng = guesses.loc[table.index]
    inside = table["actual"].between(rng["low"], rng["high"])
    print(f"\nrange holds {inside.mean():.1%} (goal 80%), average width {(rng['high'] - rng['low']).mean():.2f} F")
    print(inside.groupby(local.month.map(baselines.SEASONS)).mean().round(3).to_dict(),
          inside.groupby(level="station").mean().round(3).to_dict())
    return {"hours": len(table), "scores": scores.round(4).to_dict("index"), "best_baseline": best,
            "gain": round(float(gain.mean()), 4), "gain_95": [round(low, 4), round(high, 4)],
            "gain_vs_nbm": round(float(nbm.mean()), 4), "gain_vs_nbm_95": [round(nlow, 4), round(nhigh, 4)],
            "range_coverage": round(float(inside.mean()), 4)}


def test():
    if RESULT.exists():
        raise SystemExit(f"2026 was already scored; see {RESULT.name}. It is a one-time test.")
    settings = json.loads(SETTINGS.read_text())
    x, y = load_inputs()
    train, exam = split(x.index, TEST_START, "2027-01-01")
    models = fit_all(x[train], y[train], settings["params"], settings["trees"])
    result = compare(predict(models, x[exam], settings["widen"]), "2026 FINAL TEST")
    RESULT.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    pd.set_option("display.width", 200, "display.max_columns", 30)
    {"tune": tune, "test": test}[sys.argv[1]]()

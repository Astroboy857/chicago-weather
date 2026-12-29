import numpy as np
import pandas as pd
import pytest

import live
from config import MODELS

NOW = pd.Timestamp("2026-06-10 12:17", tz="UTC")
RUNS = {m: pd.Timestamp("2026-06-10 06:00", tz="UTC") for m in MODELS}


class Fixed:
    def __init__(self, value):
        self.value = value

    def predict(self, x):
        return np.full(len(x), self.value)


MODEL = {"models": {"ai": Fixed(0.0), "low": Fixed(-2.0), "high": Fixed(2.0)}, "widen": 0.5,
         "trained_through": "2026-05-01"}


def issue(lead, runs=RUNS, observations=True):
    target = NOW.floor("h") + pd.Timedelta(hours=lead)
    hours = pd.date_range("2026-05-05", "2026-06-11 23:00", freq="h", tz="UTC")
    rng = np.random.default_rng(0)
    forecasts = pd.concat([pd.DataFrame({
        "time": hours, "station": "ORD", "model": m, "temp_d1": 70 + i + rng.normal(0, 1, len(hours)),
        "wind_speed_d1": 5.0, "wind_dir_d1": 90.0}) for i, m in enumerate(MODELS)])
    known = hours[hours <= NOW]
    actual = pd.Series(70.0, known) if observations else pd.Series(dtype=float)
    return live.predict_station("ORD", [target], NOW, forecasts, actual, runs, MODEL, pd.Series(dtype=float))


def test_all_sources_up_uses_the_ai_with_a_range():
    row = issue(15).iloc[0]
    assert row["method"] == "ai" and row["low"] < row["ours"] < row["high"]


def test_late_model_waits_then_falls_back_and_is_flagged():
    late = {**RUNS, "ecmwf": RUNS["ecmwf"] - pd.Timedelta(days=2)}
    assert issue(15, late).empty
    row = issue(11, late).iloc[0]
    assert row["method"] == "average_corrected" and row["missing"] == "ecmwf"
    assert pd.isna(row["ecmwf"]) and 69 < row["ours"] < 71


def test_no_airport_reports_waits_then_uses_the_raw_average():
    assert issue(15, observations=False).empty
    assert issue(11, observations=False).iloc[0]["method"] == "average_raw"


def test_all_models_down_makes_no_forecast():
    assert issue(5, runs={}).empty


def test_saved_predictions_cannot_be_replaced_or_backdated(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LIVE", tmp_path)
    live.save_predictions(issue(15))
    before = next((tmp_path / "predictions").iterdir()).read_text()
    with pytest.raises(ValueError, match="replace"):
        live.save_predictions(issue(15))
    with pytest.raises(ValueError, match="after its hour"):
        live.save_predictions(issue(10).assign(issued_at=NOW + pd.Timedelta(days=1)))
    live.save_predictions(issue(14))
    assert next((tmp_path / "predictions").iterdir()).read_text().startswith(before)
    assert len(live.read_predictions()) == 2


def test_scoreboard_compares_same_hours_and_shows_losses():
    targets = pd.to_datetime(["2026-06-09 18:00Z", "2026-06-09 19:00Z"])
    saved = pd.DataFrame({"target": targets, "station": "ORD", "ours": [72.0, 75.0],
                          **{m: [73.0, 73.0] for m in MODELS}, "average_fixed": 70.0, "nbm_latest": np.nan})
    saved["gfs"] = [71.0, np.nan]
    outcomes = pd.DataFrame({"target": targets, "station": "ORD", "actual": [70.0, 70.0]})
    board = live.scoreboard(saved, outcomes, NOW)
    week = board["last_7_days"]
    assert week["ours"] == 3.5
    assert week["methods"]["gfs"] == {"theirs": 1.0, "ours": 2.0, "hours": 1}
    assert "nbm_latest" not in week["methods"]
    assert "gfs" in board["days"][0]["beaten_by"]


def test_daily_scores_each_hour_once_and_survives_an_empty_start(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LIVE", tmp_path)
    monkeypatch.setattr(live, "utc_now", lambda: NOW + pd.Timedelta(days=1))
    live.joblib.dump(MODEL, tmp_path / "model.joblib")
    live.daily()  # no predictions yet: must not crash
    prediction = issue(15)
    live.save_predictions(prediction)
    reports = pd.DataFrame({"time": prediction["target"], "station": "ORD", "actual": [68.0],
                            "reported": prediction["target"]})
    monkeypatch.setattr(live, "recent_observations", lambda *args: reports)
    live.daily()
    live.daily()
    assert len(live.read_csv(tmp_path / "outcomes.csv", [])) == 1
    board = live.json.loads((tmp_path / "latest.json").read_text())["scoreboard"]
    assert board["last_7_days"]["hours"] == 1


def test_missing_forecast_table_makes_no_forecast():
    empty = pd.DataFrame(columns=["time", "station", "model", "temp_d1", "wind_speed_d1", "wind_dir_d1"])
    target = NOW.floor("h") + pd.Timedelta(hours=5)
    out = live.predict_station("ORD", [target], NOW, empty, pd.Series(dtype=float), {}, MODEL, pd.Series(dtype=float))
    assert out.empty


def test_due_catches_up_on_skipped_daily_and_weekly_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LIVE", tmp_path)
    assert live.due(NOW) == ["hourly", "daily", "weekly"]
    (tmp_path / "latest.json").write_text('{"scored_at": "2026-06-10T01:00:00Z"}')
    (tmp_path / "retrain_log.csv").write_text("checked_at\n2026-06-08T00:00:00Z\n")
    assert live.due(NOW) == ["hourly"]
    assert live.due(NOW + pd.Timedelta(days=1)) == ["hourly", "daily"]
    assert live.due(NOW + pd.Timedelta(days=9)) == ["hourly", "daily", "weekly"]

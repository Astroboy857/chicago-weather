import json
from datetime import date

import pandas as pd
import pytest

import fetch


def observations(*rows):
    return fetch.parse_observations("station,valid,tmpf\n" + "\n".join(rows))


def test_report_before_the_hour_counts_for_the_next_hour():
    out = observations("ORD,2025-12-31 23:51,20.0")
    assert out["time"].tolist() == [pd.Timestamp("2026-01-01 00:00", tz="UTC")]


def test_closest_report_wins_and_far_or_blank_reports_are_dropped():
    out = observations(
        "ORD,2025-01-01 00:51,30.0", "ORD,2025-01-01 00:58,31.0",
        "ORD,2025-01-01 02:30,99.0", "ORD,2025-01-01 03:51,",
    )
    assert out["actual"].tolist() == [31.0]


def test_autumn_clock_change_keeps_both_1am_hours():
    # Chicago's 1 AM happens twice on 2025-11-02: at 06:00 and 07:00 UTC.
    out = observations("ORD,2025-11-02 05:51,40.0", "ORD,2025-11-02 06:51,39.0")
    local = out["time"].dt.tz_convert("America/Chicago")
    assert local.dt.hour.tolist() == [1, 1]
    assert out["time"].is_unique


def forecast_body(unit="°F"):
    hourly, units = {"time": ["2025-01-01T00:00", "2025-01-01T01:00"]}, {}
    for lead in fetch.LEAD_DAYS:
        for variable, short in fetch.VARIABLES.items():
            hourly[f"{variable}_previous_day{lead}"] = [10.5, None]
            units[f"{variable}_previous_day{lead}"] = unit if short == "temp" else fetch.UNITS[short]
    return json.dumps({"utc_offset_seconds": 0, "hourly": hourly, "hourly_units": units})


def test_missing_forecasts_stay_missing():
    out = fetch.parse_forecast(forecast_body(), "ORD", "gfs")
    assert out["temp_d1"].iloc[0] == 10.5
    assert pd.isna(out["temp_d1"].iloc[1])


def test_wrong_unit_is_rejected():
    with pytest.raises(ValueError):
        fetch.parse_forecast(forecast_body("°C"), "ORD", "gfs")


def test_year_chunks_cover_every_day_once():
    chunks = list(fetch.year_chunks(date(2024, 1, 1), date(2026, 3, 1)))
    assert chunks[0] == (date(2024, 1, 1), date(2024, 12, 31))
    assert sum((b - a).days + 1 for a, b in chunks) == (date(2026, 3, 1) - date(2024, 1, 1)).days + 1


def test_only_the_corrupt_window_is_blanked():
    times = pd.to_datetime(["2024-11-18 00:00Z", "2024-11-18 01:00Z", "2024-12-01 01:00Z", "2024-12-01 02:00Z"])
    table = pd.concat([pd.DataFrame({"time": times, "station": "ORD", "model": m, "temp_d1": 50.0})
                       for m in ("nbm", "gfs")], ignore_index=True)
    out = fetch.blank_corrupt(table)
    assert out["temp_d1"].isna().tolist() == [False, True, True, False] + [False] * 4

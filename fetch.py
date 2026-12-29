"""Phase 1: download past forecasts and actual temperatures.

Every response is saved untouched in data/raw, so a rerun only downloads what is
missing. Cleaned tables go to data/clean. Times are UTC, temperatures are F, wind
speeds are mph. Nothing is ever filled in: a gap in the source stays a gap.

Usage: python fetch.py [--end YYYY-MM-DD]     (default: yesterday, UTC)
"""
import argparse
import io
import json
import time
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import requests
import truststore

from config import CLEAN, CORRUPT, MODELS, RAW, START, STATIONS

FORECAST_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
OBS_URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
VARIABLES = {
    "temperature_2m": "temp",
    "wind_speed_10m": "wind_speed",
    "wind_direction_10m": "wind_dir",
}
UNITS = {"temp": "°F", "wind_speed": "mp/h", "wind_dir": "°"}
LEAD_DAYS = (1, 2)  # model runs started at least 24 h / 48 h before the target
PAUSE = 4  # seconds after each download; both services ask for gentle use


def request_text(url, params, check, name, waits=(0, 5, 15, 60), timeout=20):
    """Download text, retrying when the service is busy or unreachable."""
    problem = None
    for wait in waits:
        time.sleep(wait)
        try:
            response = requests.get(url, params=params, timeout=timeout)
        except requests.RequestException as error:
            problem = type(error).__name__
            continue
        if response.status_code == 429 or response.status_code >= 500:
            problem = f"HTTP {response.status_code}"
            continue
        if not response.ok:
            raise RuntimeError(f"{name}: HTTP {response.status_code} {response.text[:200]}")
        check(response.text)  # never accept a bad answer
        return response.text
    raise RuntimeError(f"{name}: gave up after {len(waits)} tries ({problem})")


def download(url, params, path, check):
    """Return the saved response, downloading it first if we don't have it."""
    if path.exists():
        return path.read_text()
    text = request_text(url, params, check, path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    print("downloaded", path.name, flush=True)
    time.sleep(PAUSE)
    return text


def year_chunks(start, end):
    """Split a date range into calendar years (inclusive start and end)."""
    while start <= end:
        stop = min(date(start.year, 12, 31), end)
        yield start, stop
        start = stop + timedelta(days=1)


def parse_forecast(text, station, model):
    """Turn one Open-Meteo response into a table with one row per hour."""
    body = json.loads(text)
    if body["utc_offset_seconds"] != 0:
        raise ValueError("expected UTC times")
    out = pd.DataFrame({"time": pd.to_datetime(body["hourly"]["time"], utc=True)})
    out["station"], out["model"] = station, model
    for lead in LEAD_DAYS:
        for variable, short in VARIABLES.items():
            key = f"{variable}_previous_day{lead}"
            unit = body["hourly_units"][key]
            if unit not in (UNITS[short], "undefined"):  # undefined = no data
                raise ValueError(f"{key}: unexpected unit {unit}")
            out[f"{short}_d{lead}"] = pd.to_numeric(pd.Series(body["hourly"][key], dtype="object"))
    return out


def parse_observations(text):
    """Turn routine airport reports into one temperature per station and hour.

    Airports report a few minutes before the hour (ORD :51, MDW :53), so a 00:51
    report is the 01:00 temperature. We keep the report closest to each hour and
    drop anything more than 15 minutes away.
    """
    raw = pd.read_csv(io.StringIO(text))
    raw["reported"] = pd.to_datetime(raw["valid"], utc=True)
    raw = raw.dropna(subset=["tmpf"])
    raw["time"] = raw["reported"].dt.round("h")
    raw["gap"] = (raw["reported"] - raw["time"]).abs()
    raw = raw[raw["gap"] <= pd.Timedelta(minutes=15)]
    raw = raw.sort_values(["station", "time", "gap"]).drop_duplicates(["station", "time"])
    return raw[["time", "station", "tmpf", "reported"]].rename(columns={"tmpf": "actual"})


def blank_corrupt(table):
    """Mark known-corrupt archive stretches as missing."""
    values = [c for c in table.columns if c not in ("time", "station", "model")]
    for model, first, last in CORRUPT:
        bad = (table["model"] == model) & table["time"].between(pd.Timestamp(first), pd.Timestamp(last))
        table.loc[bad, values] = float("nan")
    return table


KEYS = [f"{v}_previous_day{d}" for d in LEAD_DAYS for v in VARIABLES]


def forecast_params(station, model, first, last):
    lat, lon = STATIONS[station]
    return {
        "latitude": lat, "longitude": lon, "models": MODELS[model], "hourly": ",".join(KEYS),
        "start_date": first, "end_date": last, "timezone": "GMT",
        "temperature_unit": "fahrenheit", "wind_speed_unit": "mph",
    }


def check_forecast(text):
    if set(KEYS) - set(json.loads(text).get("hourly", {})):
        raise RuntimeError("Open-Meteo response is missing variables")


def observation_params(station, first, last):
    return {
        "station": station, "data": "tmpf", "report_type": 3,
        # Start an hour early: the 23:51 report is the 00:00 temperature.
        "sts": f"{first - timedelta(days=1)}T23:00:00Z",
        "ets": f"{last + timedelta(days=1)}T00:00:00Z",
        "tz": "UTC", "format": "onlycomma", "missing": "empty",
    }


def check_observations(text):
    if not text.startswith("station,valid,tmpf"):
        raise RuntimeError(f"unexpected Mesonet response: {text[:200]}")


def fetch_forecasts(end):
    tables, failures = [], []
    for station in STATIONS:
        for model in MODELS:
            for first, last in year_chunks(date.fromisoformat(START), end):
                path = RAW / "forecasts" / f"{station}_{model}_{first}_{last}.json"
                try:
                    text = download(FORECAST_URL, forecast_params(station, model, first, last), path, check_forecast)
                    tables.append(parse_forecast(text, station, model))
                except (RuntimeError, ValueError) as error:
                    failures.append(str(error))
    return tables, failures


def fetch_observations(end):
    tables, failures = [], []
    for station in STATIONS:
        for first, last in year_chunks(date.fromisoformat(START), end):
            path = RAW / "observations" / f"{station}_{first}_{last}.csv"
            try:
                text = download(OBS_URL, observation_params(station, first, last), path, check_observations)
                tables.append(parse_observations(text))
            except (RuntimeError, ValueError) as error:
                failures.append(str(error))
    return tables, failures


def download_all(end):
    """Download everything up to `end` and write the clean tables."""
    truststore.inject_into_ssl()  # trust the same certificates as the computer does
    forecasts, failures = fetch_forecasts(end)
    observations, more = fetch_observations(end)
    failures += more
    if failures:
        raise SystemExit("INCOMPLETE, nothing written to data/clean:\n" + "\n".join(failures))

    start = pd.Timestamp(START, tz="UTC")
    stop = pd.Timestamp(end, tz="UTC") + pd.Timedelta(hours=23)
    actual = pd.concat(observations).drop_duplicates(["station", "time"])
    actual = actual[actual["time"].between(start, stop)]
    CLEAN.mkdir(parents=True, exist_ok=True)
    blank_corrupt(pd.concat(forecasts, ignore_index=True)).to_parquet(CLEAN / "forecasts.parquet", index=False)
    actual.to_parquet(CLEAN / "observations.parquet", index=False)
    print("saved data/clean/forecasts.parquet and data/clean/observations.parquet")


def yesterday():
    return datetime.now(timezone.utc).date() - timedelta(days=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--end", type=date.fromisoformat, default=yesterday())
    download_all(parser.parse_args().end)

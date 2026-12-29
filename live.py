"""Phase 4: make, score and publish live forecasts.

python live.py hourly   issue new predictions and publish live/latest.json
python live.py daily    compare past predictions with what happened
python live.py weekly   retrain; promote only if better on unseen recent data
python live.py due      print which of these jobs should run now

Files in live/ (the `data` branch on GitHub):
  predictions/YYYY-MM.csv  one row per station and target hour, append-only
  outcomes.csv             actual temperatures for those hours, append-only
  retrain_log.csv          every retraining decision
  model.joblib             the model in use
  latest.json              the one file the iPhone app reads
"""
import itertools
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import joblib
import pandas as pd
import truststore

import fetch
import model
from config import ISSUE_HOURS, MODELS, ROOT, STATIONS, TEST_START

LIVE = ROOT / "live"
HOUR = pd.Timedelta(hours=1)
HISTORY_DAYS = 34  # enough for the 30-day bias correction
WAIT_UNTIL = 12  # if a source is down, wait until 12 hours ahead, then fall back
HOLDOUT_DAYS = 28
COLUMNS = ["issued_at", "target", "station", "ours", "low", "high", "method", "missing",
           "average_fixed", *MODELS, "nbm_latest", "trained_through"]

# Where Open-Meteo says which run is public, and how often long-enough runs start.
RUN_INFO = {
    "gfs": ("ncep_gfs013", 6), "ecmwf": ("ecmwf_ifs025", 6), "icon": ("dwd_icon_global_native", 6),
    "gem": ("cmc_gem_gdps_15km", 12), "hrrr": ("ncep_hrrr_conus", 6), "nbm": ("ncep_nbm_conus", 1),
}
QUICK = {"waits": (0, 10, 30), "timeout": 30}


def utc_now():
    return pd.Timestamp.now(tz="UTC")


# ---------- files ----------

def read_csv(path, columns):
    table = pd.read_csv(path) if path.exists() else pd.DataFrame(columns=columns)
    for column in ("issued_at", "target"):
        if column in table:
            table[column] = pd.to_datetime(table[column], utc=True)
    return table


def read_predictions():
    files = sorted((LIVE / "predictions").glob("*.csv")) or [LIVE / "no predictions yet"]
    return pd.concat([read_csv(f, COLUMNS) for f in files], ignore_index=True)


def append(path, table):
    """Add rows to the end of a file. Existing lines are never touched."""
    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(path, mode="a", header=not path.exists(), index=False, float_format="%.2f",
                 date_format="%Y-%m-%dT%H:%M:%SZ")


def save_predictions(new):
    """Append predictions, refusing repeats and anything at or past its hour."""
    if new.empty:
        return
    done = set(read_predictions()[["target", "station"]].itertuples(index=False, name=None))
    if done & set(new[["target", "station"]].itertuples(index=False, name=None)):
        raise ValueError("refusing to replace a saved prediction")
    if not (new["issued_at"] < new["target"]).all():
        raise ValueError("refusing to save a prediction after its hour")
    for month, rows in new.groupby(new["target"].dt.strftime("%Y-%m")):
        append(LIVE / "predictions" / f"{month}.csv", rows[COLUMNS])


# ---------- downloads ----------

def newest_runs(problems):
    """Start time of the newest public run of each model."""
    runs = {}
    for name, (run_id, _) in RUN_INFO.items():
        url = f"https://api.open-meteo.com/data/{run_id}/static/meta.json"
        try:
            info = json.loads(fetch.request_text(url, {}, lambda text: None, f"{name} run time", **QUICK))
            runs[name] = pd.Timestamp(info["last_run_initialisation_time"], unit="s", tz="UTC")
        except (RuntimeError, ValueError, KeyError) as error:
            problems.append(f"{name}: run time unavailable ({error})")
    return runs


def run_is_ready(name, target, runs):
    """Is the run we need for this target public?

    Open-Meteo returns an older run's value when the right one is late, so a
    number alone does not prove the source is up to date.
    """
    needed = (target - 24 * HOUR).floor(f"{RUN_INFO[name][1]}h")
    return name in runs and runs[name] >= needed


def recent_forecasts(now, problems):
    first, last = (now - timedelta(days=HISTORY_DAYS)).date(), (now + timedelta(days=1)).date()

    def get(job):
        station, name = job
        try:
            text = fetch.request_text(fetch.FORECAST_URL, fetch.forecast_params(station, name, first, last),
                                      fetch.check_forecast, f"{name} at {station}", **QUICK)
            return fetch.parse_forecast(text, station, name)
        except (RuntimeError, ValueError) as error:
            problems.append(str(error))

    with ThreadPoolExecutor(max_workers=3) as pool:  # three at a time is still gentle
        tables = [t for t in pool.map(get, itertools.product(STATIONS, MODELS)) if t is not None]
    return pd.concat(tables) if tables else pd.DataFrame(columns=["time", "station", "model", "temp_d1", "wind_speed_d1", "wind_dir_d1"])


def newest_nbm(station, now, problems):
    """The freshest NBM forecast, saved only so we can compare against it."""
    lat, lon = STATIONS[station]
    params = {"latitude": lat, "longitude": lon, "models": MODELS["nbm"], "hourly": "temperature_2m",
              "start_date": now.date(), "end_date": (now + timedelta(days=1)).date(),
              "timezone": "GMT", "temperature_unit": "fahrenheit"}
    try:
        text = fetch.request_text("https://api.open-meteo.com/v1/forecast", params, lambda t: None,
                                  f"{station} newest nbm", **QUICK)
        hourly = json.loads(text)["hourly"]
        return pd.Series(hourly["temperature_2m"], pd.to_datetime(hourly["time"], utc=True), dtype=float)
    except (RuntimeError, ValueError, KeyError) as error:
        problems.append(str(error))
        return pd.Series(dtype=float)


def recent_observations(first, now, problems):
    """Both airports in one request, which is what the Mesonet asks for."""
    try:
        text = fetch.request_text(fetch.OBS_URL, fetch.observation_params(list(STATIONS), first, now.date()),
                                  fetch.check_observations, "airport reports", **QUICK)
        return fetch.parse_observations(text)
    except (RuntimeError, ValueError) as error:
        problems.append(str(error))
        return pd.DataFrame(columns=["time", "station", "actual", "reported"])


# ---------- hourly ----------

def predict_station(station, targets, now, forecasts, actual, runs, live, nbm_now):
    """Predictions for the target hours that are ready to be issued."""
    hours = pd.date_range((now - timedelta(days=HISTORY_DAYS)).floor("D"), max(targets), freq="h", name="time")
    mine = forecasts[forecasts["station"] == station]
    wide = {c: mine.pivot(index="time", columns="model", values=c).reindex(index=hours, columns=list(MODELS))
            .astype(float) for c in ("temp_d1", "wind_speed_d1", "wind_dir_d1")}
    temp = wide["temp_d1"].copy()
    for target in targets:
        for name in MODELS:
            if not run_is_ready(name, target, runs):
                temp.loc[target, name] = float("nan")
    actual = actual.reindex(hours).astype(float)
    x = model.make_inputs(station, temp, wide["wind_speed_d1"], wide["wind_dir_d1"], actual)
    guess = model.predict(live["models"], x.loc[targets], live["widen"])
    corrected = temp - model.baselines.recent_bias(temp, actual)

    rows = []
    for target in targets:
        missing = [m for m in MODELS if pd.isna(temp.loc[target, m])]
        no_reports = corrected.loc[target].isna().all()
        can_wait = target - now > WAIT_UNTIL * HOUR
        if len(missing) == len(MODELS) or (can_wait and (missing or no_reports)):
            continue  # a later run may fill the gap in time
        row = {"issued_at": now.floor("s"), "target": target, "station": station,
               "missing": " ".join(missing), **temp.loc[target], "nbm_latest": nbm_now.get(target),
               "trained_through": live["trained_through"], "low": None, "high": None,
               "average_fixed": corrected.loc[target].mean(skipna=False)}
        if not missing and pd.notna(x.loc[target, "base"]):
            row.update(method="ai", ours=guess.loc[target, "ai"], low=guess.loc[target, "low"],
                       high=guess.loc[target, "high"])
        elif not no_reports:
            row.update(method="average_corrected", ours=corrected.loc[target].mean())
        else:  # no airport reports to correct with
            row.update(method="average_raw", ours=temp.loc[target].mean())
        rows.append(row)
    return pd.DataFrame(rows, columns=COLUMNS)


def hourly():
    now, problems = utc_now(), []
    live = joblib.load(LIVE / "model.joblib")
    saved = read_predictions()
    observations = recent_observations((now - timedelta(days=HISTORY_DAYS)).date(), now, problems)
    # The last 15 hours are all checked, so a skipped run is caught up. This gives
    # no advantage: the inputs still stop at what was known 15 hours ahead.
    window = pd.date_range(now.ceil("h") + HOUR, (now + ISSUE_HOURS * HOUR).floor("h"), freq="h")
    runs, forecasts = newest_runs(problems), recent_forecasts(now, problems)
    for station in STATIONS:
        done = set(saved.loc[saved["station"] == station, "target"])
        targets = [t for t in window if t not in done]
        if not targets:
            continue
        actual = observations[observations["station"] == station].set_index("time")["actual"]
        new = predict_station(station, targets, now, forecasts, actual, runs, live,
                              newest_nbm(station, now, problems))
        save_predictions(new)
        print(f"{station}: issued {len(new)} of {len(targets)} open hours", new["method"].value_counts().to_dict())
    for name in MODELS:
        if not run_is_ready(name, window[-1], runs) and not any(p.startswith(name) for p in problems):
            problems.append(f"{name}: newest run is late")
    publish(now, problems, observations)


# ---------- daily ----------

def daily():
    now, problems = utc_now(), []
    saved, known = read_predictions(), read_csv(LIVE / "outcomes.csv", ["target", "station", "actual"])
    open_rows = saved.merge(known, on=["target", "station"], how="left")
    open_rows = open_rows[open_rows["actual"].isna() & (open_rows["target"] <= now - HOUR)
                          & (open_rows["target"] > now - timedelta(days=30))]
    if len(open_rows):
        observations = recent_observations(open_rows["target"].min().date(), now, problems)
        new = open_rows[["target", "station"]].merge(
            observations.rename(columns={"time": "target"}), on=["target", "station"])
        if len(new):
            append(LIVE / "outcomes.csv", new[["target", "station", "actual"]].sort_values(["target", "station"]))
        print(f"scored {len(new)} of {len(open_rows)} open predictions")
    publish(now, problems, scored=not problems)


def scoreboard(saved, outcomes, now):
    """Our MAE against each method over 7 and 30 days, plus a daily record.

    Each comparison uses exactly the hours where both sides have a forecast.
    """
    table = saved.merge(outcomes, on=["target", "station"])
    methods = [*MODELS, "average_fixed", "nbm_latest"]
    miss = table[["ours", *methods]].astype(float).sub(table["actual"].astype(float), axis=0).abs()

    def compare(rows):
        out = {"hours": len(rows), "ours": rnd(rows["ours"].mean()), "methods": {}}
        for name in methods:
            both = rows[rows[name].notna()]
            if len(both):
                out["methods"][name] = {"theirs": rnd(both[name].mean()), "ours": rnd(both["ours"].mean()),
                                        "hours": len(both)}
        return out

    result = {f"last_{d}_days": compare(miss[table["target"] > now - timedelta(days=d)]) for d in (7, 30)}
    recent = miss[table["target"] > now - timedelta(days=30)]
    day = table.loc[recent.index, "target"].dt.tz_convert("America/Chicago").dt.strftime("%Y-%m-%d")
    result["days"] = []
    for date, rows in recent.groupby(day):
        entry = compare(rows)
        beaten_by = [m for m in MODELS if m in entry["methods"]
                     and entry["methods"][m]["theirs"] < entry["methods"][m]["ours"]]
        result["days"].append({"date": date, "hours": entry["hours"], "ours": entry["ours"], "beaten_by": beaten_by})
    return result


# ---------- publish ----------

def rnd(value, digits=2):
    return None if value is None or pd.isna(value) else round(float(value), digits)


def stamp(time_):
    return time_.strftime("%Y-%m-%dT%H:%M:%SZ")


def publish(now, problems, observations=None, scored=False):
    """Write the small JSON file the app reads."""
    path = LIVE / "latest.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    saved, outcomes = read_predictions(), read_csv(LIVE / "outcomes.csv", ["target", "station", "actual"])
    stations = {}
    for station in STATIONS:
        current = old.get("stations", {}).get(station, {}).get("current")
        if observations is not None and (observations["station"] == station).any():
            last = observations[observations["station"] == station].sort_values("reported").iloc[-1]
            current = {"temp": rnd(last["actual"], 1), "reported_at": stamp(last["reported"])}
        ahead = saved[(saved["station"] == station) & (saved["target"] > now)].sort_values("target")
        stations[station] = {"current": current, "hours": [
            {"time": stamp(r.target), "temp": rnd(r.ours, 1), "low": rnd(r.low, 1), "high": rnd(r.high, 1),
             "method": r.method, "missing": r.missing.split() if isinstance(r.missing, str) else [],
             "issued_at": stamp(r.issued_at)} for r in ahead.itertuples()]}
    if observations is None:  # daily and weekly jobs don't check the forecast sources
        problems = list(dict.fromkeys(old.get("problems", []) + problems))
    body = {
        "updated_at": stamp(now), "units": "F", "stations": stations, "problems": problems,
        "scored_at": stamp(now) if scored else old.get("scored_at"),
        "scoreboard": scoreboard(saved, outcomes, now),
        "model_trained_through": str(joblib.load(LIVE / "model.joblib")["trained_through"]),
        "credit": "Weather data by Open-Meteo.com (CC BY 4.0), modified by combining models. "
                  "Observations from the Iowa Environmental Mesonet.",
    }
    path.write_text(json.dumps(body, separators=(",", ":"), allow_nan=False) + "\n")
    print("published; problems:", problems or "none")


# ---------- weekly ----------

def train(x, y, rows, settings):
    return {"models": model.fit_all(x[rows], y[rows], settings["params"], settings["trees"]),
            "widen": settings["widen"],
            "trained_through": str(x.index.get_level_values("time")[rows].max().date())}


def retrain():
    """Train on everything except the last 28 days, and compare on those 28 days.

    The winner is used exactly as tested. It is not refitted on the 28 days, so
    next week's comparison is still on data neither model has seen.
    """
    settings = json.loads(model.SETTINGS.read_text())
    x, y = model.load_inputs()
    hours = x.index.get_level_values("time")
    start = (hours.max() + HOUR).floor("D") - timedelta(days=HOLDOUT_DAYS)
    train_rows, holdout = model.split(x.index, start.date(), (start + timedelta(days=HOLDOUT_DAYS + 1)).date())
    path = LIVE / "model.joblib"
    if path.exists():
        live = joblib.load(path)
    else:  # first ever run: begin with the model that passed the 2026 test
        live = train(x, y, model.split(x.index, TEST_START, TEST_START)[0], settings)
        LIVE.mkdir(exist_ok=True)
        joblib.dump(live, path, compress=3)
    if pd.Timestamp(live["trained_through"], tz="UTC") >= start:
        raise SystemExit("live model has already seen the comparison period")

    new = train(x, y, train_rows, settings)
    mae = {name: float((model.predict(m["models"], x[holdout], m["widen"])["ai"] - y[holdout]).abs().mean())
           for name, m in (("live", live), ("new", new))}
    promoted = mae["new"] < mae["live"]
    if promoted:
        joblib.dump(new, path, compress=3)
    row = {"checked_at": stamp(utc_now()), "holdout_start": start.date(), "hours": int(holdout.sum()),
           "live_mae": round(mae["live"], 4), "new_mae": round(mae["new"], 4), "promoted": promoted,
           "new_trained_through": new["trained_through"]}
    log = LIVE / "retrain_log.csv"
    pd.DataFrame([row]).to_csv(log, mode="a", header=not log.exists(), index=False)
    print(row)


def weekly():
    fetch.download_all(fetch.yesterday())
    retrain()
    publish(utc_now(), [])


# ---------- what to run ----------

def due(now=None):
    """Jobs that should run now.

    GitHub delays and skips scheduled runs, so we don't rely on a separate daily or
    weekly schedule. Every run asks what is overdue instead.
    """
    now = now or utc_now()
    jobs = ["hourly"]
    path, log = LIVE / "latest.json", LIVE / "retrain_log.csv"
    scored_at = json.loads(path.read_text()).get("scored_at") if path.exists() else None
    if scored_at is None or pd.Timestamp(scored_at).date() < now.date():
        jobs.append("daily")
    checked = pd.to_datetime(pd.read_csv(log)["checked_at"], utc=True).max() if log.exists() else None
    if checked is None or now - checked >= timedelta(days=7):
        jobs.append("weekly")
    return jobs


if __name__ == "__main__":
    truststore.inject_into_ssl()
    if sys.argv[1] == "due":
        print(*due())
    else:
        {"hourly": hourly, "daily": daily, "weekly": weekly}[sys.argv[1]]()

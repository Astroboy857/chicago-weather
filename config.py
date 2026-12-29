"""Shared settings: stations, models, dates, folders."""
from pathlib import Path

ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw"
CLEAN = ROOT / "data" / "clean"
START = "2024-01-01"

# Coordinates come from the Iowa Environmental Mesonet station records.
STATIONS = {
    "ORD": (41.9602, -87.9316),
    "MDW": (41.7860, -87.7524),
}

# Our name -> Open-Meteo model ID. We use the plain global versions of GFS, ICON
# and GEM. The "seamless" versions blend in regional models: for Chicago, GFS
# seamless simply returns HRRR, which would count HRRR twice.
MODELS = {
    "gfs": "ncep_gfs_global",
    "ecmwf": "ecmwf_ifs025",  # 0.25 degree version: longest history
    "icon": "icon_global",
    "gem": "gem_global",
    "hrrr": "ncep_hrrr_conus",
    "nbm": "ncep_nbm_conus",
}

# Each forecast is issued 15 hours before its target hour. By then every model run
# we use is public (the slowest, ECMWF, publishes about 8 hours after a run that
# starts 24 hours before the target).
ISSUE_HOURS = 15
# Allow an hour for an airport report to reach us, so when we issue a forecast the
# newest usable actual temperature is for 16 hours before the target.
OBS_DELAY_HOURS = 1

# 2026 is the final exam: it is scored once, in Phase 3.
TEST_START = "2026-01-01"

# Stretches where the archive itself is corrupt: (model, first hour, last hour).
# They become missing in data/clean; data/raw is left alone. We found this one by
# comparing models with each other: NBM sat near 71 F day and night, up to 50 F
# above every other model, with wind direction stuck at 0.
CORRUPT = [("nbm", "2024-11-18 01:00Z", "2024-12-01 01:00Z")]

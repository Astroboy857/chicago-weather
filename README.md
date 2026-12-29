# wethr

Goal: hourly temperature forecasts for O'Hare (ORD) and Midway (MDW) that are
measurably more accurate than any single weather model.

Status: **paused on 2026-12-29.** All five phases are built and the AI model passed its
2026 test, but the scheduled jobs are off, so the app has no new forecasts. To resume:
`gh workflow enable live.yml`, then `gh workflow run live.yml`. Still unproven: whether
GitHub starts the schedule reliably (it managed one automatic run on the first day).
Forecasts are issued **15 hours** before the hour they predict.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

No API keys are needed.

## Phase 1: data

```bash
.venv/bin/python fetch.py          # download (a few minutes the first time)
.venv/bin/python report.py         # row counts, missing data, samples
.venv/bin/python -m pytest -q      # tests
```

`fetch.py` keeps every response in `data/raw` and only downloads what is missing.
The current year is saved under its end date, so use `--end YYYY-MM-DD` to reuse
an earlier download. If any download fails, it lists the failures and writes no
clean data. `data/` is not in git.

### Decisions

- **UTC everywhere.** Chicago has a 23-hour and a 25-hour day each year; UTC does
  not. Local time is only for display and hour-of-day breakdowns.
- **Matching reports to hours.** Airports report at about :51 or :53, so a 00:51
  report counts as 01:00. Reports over 15 minutes from the hour are dropped.
- **Units.** Fahrenheit and mph, checked on every forecast response.
- **Gaps stay gaps.** Nothing is filled in by us. Open-Meteo itself interpolates
  models that only publish every 3 hours, such as ECMWF 0.25°.
- **Plain global GFS, ICON and GEM.** For Chicago, "seamless" GFS returned the
  same values as HRRR, which would count HRRR twice.
- **`_d1` and `_d2` columns** are forecasts from runs that *started* at least 24 or
  48 hours before the target. A run is published hours after it starts, so `_d1`
  was often not public 24 hours ahead. Later phases must allow for that delay.

- **One corrupt stretch removed.** NBM from 2024-11-18 01:00 to 2024-12-01 01:00
  UTC is wrong in the archive (about 71 F around the clock), so the clean data
  marks it missing. See `CORRUPT` in `config.py`.

## Phase 2: baselines

```bash
.venv/bin/python baselines.py
```

Scores each model, their average, each model with a 30-day bias correction
(`_fixed`), and the average of the corrected models (`average_fixed`).

- **Why 15 hours.** The slowest model, ECMWF, took about 8 hours to publish a run
  that starts 24 hours before the target. 15 hours leaves about an hour of margin.
- **Bias correction** subtracts the average error of the last 30 days, using only
  actuals from at least 16 hours before the target. Tests check this.
- **Same hours for all.** An hour counts only if every method has a prediction.
- **2026 is held back** here and scored once, in Phase 3.

## Phase 3: the AI model

```bash
.venv/bin/python model.py tune     # about 4 minutes, uses 2024-2025 only
.venv/bin/python model.py test     # refuses to run again once 2026 is scored
```

- **What it learns.** It starts from `average_fixed` and predicts how far off that
  will be. Gradient boosting builds many small decision trees, each fixing the
  mistakes of the ones before it.
- **scikit-learn, not LightGBM.** Same kind of model, but LightGBM needs an extra
  system library on a Mac.
- **Tuning.** For each quarter of 2025, train on everything before it and score it.
  Settings were then frozen in `settings.json` before 2026 was scored.
- **Likely range.** Two more models predict the 10th and 90th percentiles. They were
  too narrow on 2025 (74% inside), so each side is widened by 0.33 F.
- **Confidence interval.** Resamples whole weeks, because nearby hours share weather.

### 2026 result (Jan 1 to Dec 27, 16,887 station-hours, scored once)

| Method | MAE (F) |
|---|---|
| **AI model** | **1.71** |
| Average of corrected models (best baseline) | 1.82 |
| NBM (best single model) | 2.05 |

Gain over the best baseline: 0.107 F (95% interval 0.067 to 0.146). The likely range
held 80.4% of actual temperatures. Full numbers are in `test_2026.json`.

**Limits.** Every method uses runs that started at least 24 hours before the target.
NBM and HRRR publish hourly, so newer versions exist 15 hours ahead and could be more
accurate; the archive does not include them. The model lost to the best baseline in
September 2026, ran 0.3 F warm, and its range held only 74% in spring.

## Phase 4: running by itself

GitHub Actions (`.github/workflows/live.yml`) starts three times an hour and runs
whatever is due:

| Job | When | What it does |
|---|---|---|
| `hourly` | Every start | Predicts the hour 15 hours ahead, plus any hours missed |
| `daily` | First start of each UTC day | Compares past predictions with actual temperatures |
| `weekly` | 7 days after the last one | Runs the tests, retrains, compares old and new models |

GitHub often delays or skips scheduled runs, so there are spare starts, and every
start checks what is overdue. If the schedule stops for more than about 14 hours,
some hours will have no prediction.

Code is on the `main` branch. Everything the jobs write is on the `data` branch,
including `latest.json`, the one file the app reads.

- **Predictions are never edited.** Each row has its issue time. The code refuses to
  replace a row or save one after its hour, the workflow refuses to publish if an old
  line changed, and the `data` branch history shows when each row appeared.
- **Late or missing models.** Open-Meteo returns an older run's value when the right
  one is late, so we check each model's published run time. We wait until 12 hours
  ahead, then use the average of the remaining corrected models. That hour is flagged
  and has no likely range.
- **No airport reports.** Without them we can't correct the models, so we use the
  plain average and flag it. We wait until 12 hours ahead here too.
- **Retraining.** The new model trains on everything except the last 28 days, then
  both models are compared on those 28 days. The new one goes live only if it wins.
  Every decision is in `retrain_log.csv`.
- **The newest NBM** is saved with each prediction (`nbm_latest`) but is not used by
  our model. It shows how we do against the freshest NBM run.

Run a job by hand with `gh workflow run live.yml -f job=hourly`, or locally with
`python live.py hourly` after putting the `data` branch in `live/`.

**Cost.** Free: standard GitHub runners cost nothing for public repositories. In a
private repo the jobs would use up GitHub's monthly allowance. GitHub may delay or
skip scheduled runs when busy, and turns schedules off after 60 days without activity
in the repository. Failed runs show up in the Actions tab.

## Phase 5: iPhone app

Open `ios/wethr.xcodeproj` in Xcode and press Run (iOS 26 or later). To run it on a
real iPhone, pick your team under Signing & Capabilities and change the bundle ID from
`com.example.wethr` to your own. After editing `ios/project.yml`, run `xcodegen` in `ios/`.

```bash
xcodebuild test -project ios/wethr.xcodeproj -scheme wethr \
  -destination 'platform=iOS Simulator,name=iPhone 17e'
```

- **Forecast** and the **scoreboard** come from `latest.json`. The last good copy is
  saved on the phone, and shown with its age when offline or over 6 hours old.
- **Current temperature** is the newer of the National Weather Service reading and the
  one in `latest.json`, because our jobs can run hours apart.
- **Alerts** come straight from the National Weather Service and are shown word for
  word. A failed check says so; it never looks like "no alerts".
- **Scoreboard** counts both airports, and marks each day a single model beat us.

## Data sources

- Forecasts: [Open-Meteo](https://open-meteo.com/) (CC BY 4.0; free tier is for
  non-commercial use), from NOAA, ECMWF, DWD and the Canadian Weather Service.
- Alerts and current temperature: [National Weather Service](https://www.weather.gov/).
- Observations: [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/).

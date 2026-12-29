"""Phase 1 check: row counts, missing data, gaps, and sample rows."""
import pandas as pd

from config import CLEAN, START

pd.set_option("display.width", 200, "display.max_columns", 30, "display.max_rows", 100)


def longest_gap(missing):
    """Length of the longest run of True values."""
    return int(missing.groupby((~missing).cumsum()).sum().max())


def main():
    fc = pd.read_parquet(CLEAN / "forecasts.parquet")
    ob = pd.read_parquet(CLEAN / "observations.parquet")
    hours = pd.date_range(pd.Timestamp(START, tz="UTC"), fc["time"].max(), freq="h")
    print(f"{hours[0]} to {hours[-1]}: {len(hours):,} hours per station")
    print(f"forecast rows {len(fc):,}, observation rows {len(ob):,}")
    print("duplicate rows:", fc.duplicated(["time", "station", "model"]).sum(),
          "forecast,", ob.duplicated(["time", "station"]).sum(), "observation")

    print("\nACTUAL TEMPERATURES (F)")
    for station, group in ob.groupby("station"):
        series = group.set_index("time")["actual"].reindex(hours)
        jump = series.diff().abs()
        print(f"{station}: {series.notna().sum():,} hours, {series.isna().mean():.2%} missing, "
              f"longest gap {longest_gap(series.isna())} h, range {series.min()} to {series.max()}, "
              f"biggest 1-hour change {jump.max():.1f} at {jump.idxmax()}")

    print("\nFORECASTS: first value, then % missing AFTER that first value")
    rows = []
    for (model, station), group in fc.groupby(["model", "station"]):
        group = group.set_index("time")
        first = group["temp_d1"].first_valid_index()
        since = group.loc[first:]
        rows.append({
            "model": model, "station": station, "first_d1": f"{first:%Y-%m-%d %H}Z",
            "hours_d1": group["temp_d1"].notna().sum(),
            "miss_temp_d1": since["temp_d1"].isna().mean() * 100,
            "miss_wind_d1": since["wind_speed_d1"].isna().mean() * 100,
            "miss_temp_d2": since["temp_d2"].isna().mean() * 100,
            "gap_h_d1": longest_gap(since["temp_d1"].isna()),
            "min": group["temp_d1"].min(), "max": group["temp_d1"].max(),
        })
    print(pd.DataFrame(rows).round(2).to_string(index=False))

    wide = fc.pivot(index=["time", "station"], columns="model", values="temp_d1")
    table = wide.join(ob.set_index(["time", "station"])["actual"])
    year = table.index.get_level_values("time").year
    print("\nHOURS WITH ALL 6 MODELS AND AN ACTUAL (both stations)")
    print(table.dropna().groupby(year[table.notna().all(axis=1)]).size().to_string())

    print("\nSAMPLE: 24-hour-class forecasts next to actuals (F)")
    print(table.dropna().iloc[[0, 1, len(table.dropna()) // 2, len(table.dropna()) // 2 + 1, -2, -1]])


if __name__ == "__main__":
    main()

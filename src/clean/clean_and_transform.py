#!/usr/bin/env python3
import argparse
from pathlib import Path
import pandas as pd


def main() -> None:
    p = argparse.ArgumentParser(
        description="Normalize StatusInvest dividend CSV into monthly canonical dataset."
    )
    p.add_argument(
        "--input",
        default="data/raw/fundsexplorer/metadata/statusinvest_dividends.csv",
        help="Path to raw StatusInvest CSV (ticker,date,dividend)",
    )
    p.add_argument(
        "--out",
        default="data/clean/distributions_monthly.parquet",
        help="Output parquet path",
    )
    p.add_argument(
        "--start",
        default="2022-01-01",
        help="Keep months >= this date (YYYY-MM-DD). Use 1900-01-01 to keep all.",
    )
    args = p.parse_args()

    inp = Path(args.input)
    outp = Path(args.out)
    outp.parent.mkdir(parents=True, exist_ok=True)

    # utf-8-sig strips BOM (fixes 'ticker' head issues)
    df = pd.read_csv(inp, encoding="utf-8-sig")
    df.columns = [c.strip().lower() for c in df.columns]

    required = {"ticker", "date", "dividend"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing columns {missing}. Found: {df.columns.tolist()}")

    df["ticker"] = df["ticker"].astype(str).str.strip().str.upper()

    # Parse dd/mm/yyyy
    df["pay_date"] = pd.to_datetime(df["date"], format="%d/%m/%Y", errors="coerce")

    min_ok = pd.Timestamp("2000-01-01")
    max_ok = pd.Timestamp.today().normalize() + pd.Timedelta(days=45)

    before = len(df)
    mask = (df["pay_date"] >= min_ok) & (df["pay_date"] <= max_ok)
    dropped = before - int(mask.sum())

    if dropped:
        bad_examples = df.loc[~mask, ["ticker", "date"]].head(20)
        print(f"[WARN] Dropping {dropped} rows with out-of-range pay_date.")
        print(bad_examples.to_string(index=False))

    df = df.loc[mask].copy()

    bad = df["pay_date"].isna().sum()
    if bad:
        examples = df.loc[df["pay_date"].isna(), "date"].head(10).tolist()
        raise ValueError(f"Unparseable dates: {bad}. example: {examples}")

    # dividend numeric
    df["dividend"] = pd.to_numeric(df["dividend"], errors="coerce")
    badv = df["dividend"].isna().sum()
    if badv:
        examples = (
            df.loc[df["dividend"].isna(), ["ticker", "date"]]
            .head(10)
            .to_dict("records")
        )
        raise ValueError(f"Unparseable dividends: {badv}. Examples: {examples}")

    # drop exact duplicates
    before_dedup = len(df)
    df = df.drop_duplicates(subset=["ticker", "pay_date", "dividend"])
    dups_dropped = before_dedup - len(df)

    # Month Key (first day of month as datetime64)
    df["month"] = pd.to_datetime(df["pay_date"].values.astype("datetime64[M]"))

    # Aggregate to monthly totals per fund
    monthly = (
        df.groupby(["ticker", "month"], as_index=False)
        .agg(
            dividend=("dividend", "sum"),
            n_payments=("dividend", "size"),
            min_pay_date=("pay_date", "min"),
            max_pay_date=("pay_date", "max"),
        )
    )

    # Filter to project scope
    start = pd.to_datetime(args.start)
    monthly = monthly[monthly["month"] >= start].copy()

    # sort for time series sanity
    monthly = monthly.sort_values(["ticker", "month"], kind="mergesort")

    monthly.to_parquet(outp, index=False)

    print(f"[OK] Wrote {outp}")
    print(f"[INFO] rows={len(monthly):,} tickers={monthly['ticker'].nunique():,}")
    print(f"[INFO] month_range={monthly['month'].min().date()} → {monthly['month'].max().date()}")
    print(f"[INFO] duplicates_dropped={dups_dropped:,} (exact duplicates)")


if __name__ == "__main__":
    main()

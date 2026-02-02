#!/usr/bin/env python3
import argparse
import asyncio
import json
from pathlib import Path
from typing import Optional

import pandas as pd
from playwright.async_api import async_playwright

API_URL = "https://statusinvest.com.br/fii/companytickerprovents"


def load_tickers(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8") as f:
        tickers = json.load(f)
    return [t.strip().upper() for t in tickers if isinstance(t, str) and t.strip()]


def get_scraped_tickers(csv_path: Path) -> set[str]:
    if (not csv_path.exists()) or csv_path.stat().st_size == 0:
        return set()
    df = pd.read_csv(csv_path, encoding="utf-8-sig")
    if df.empty or "ticker" not in df.columns:
        return set()
    return set(df["ticker"].astype(str).str.upper().unique())


def normalize_payload(ticker: str, payload) -> Optional[pd.DataFrame]:
    # payload can be dict with key assetEarningsModels OR a list directly
    if isinstance(payload, dict) and "assetEarningsModels" in payload:
        payload = payload["assetEarningsModels"]

    if not isinstance(payload, list) or len(payload) == 0:
        return None

    df = pd.DataFrame(payload)
    if "v" not in df.columns:
        return None

    # Prefer payment date (pd) if exists, else ex-date (ed)
    if "pd" in df.columns:
        df["date"] = df["pd"]
    elif "ed" in df.columns:
        df["date"] = df["ed"]
    else:
        return None

    df["ticker"] = ticker
    df["dividend"] = pd.to_numeric(df["v"], errors="coerce")

    out = df[["ticker", "date", "dividend"]].dropna()
    out = out[out["dividend"] >= 0]
    out = out.drop_duplicates(subset=["ticker", "date", "dividend"])

    return out if not out.empty else None


async def run(tickers_file: Path, out_csv: Path, sleep_s: float) -> None:
    if not tickers_file.exists():
        raise FileNotFoundError(f"Missing tickers file: {tickers_file}")

    out_csv.parent.mkdir(parents=True, exist_ok=True)

    all_tickers = load_tickers(tickers_file)
    scraped = get_scraped_tickers(out_csv)
    remaining = [t for t in all_tickers if t not in scraped]
    print(f"[INFO] StatusInvest scrape. Remaining tickers: {len(remaining)}")

    write_header = (not out_csv.exists()) or out_csv.stat().st_size == 0

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36"
            )
        )

        for i, ticker in enumerate(remaining, 1):
            try:
                resp = await context.request.get(
                    API_URL,
                    params={"ticker": ticker, "chartProventsType": "1"},
                    headers={
                        "Accept": "application/json, text/plain, */*",
                        "Referer": f"https://statusinvest.com.br/fii/{ticker.lower()}",
                    },
                    timeout=30_000,
                )

                if resp.status != 200:
                    print(f"[{i}/{len(remaining)}] {ticker}: HTTP {resp.status}")
                    await asyncio.sleep(sleep_s)
                    continue

                payload = await resp.json()
                df_out = normalize_payload(ticker, payload)

                if df_out is None:
                    print(f"[{i}/{len(remaining)}] {ticker}: no usable rows")
                else:
                    df_out.to_csv(
                        out_csv,
                        mode="a",
                        index=False,
                        header=write_header,
                        encoding="utf-8-sig",
                    )
                    write_header = False
                    print(f"[{i}/{len(remaining)}] {ticker}: wrote {len(df_out)} rows")

                await asyncio.sleep(sleep_s)

            except Exception as e:
                print(f"[{i}/{len(remaining)}] {ticker}: error: {e}")
                await asyncio.sleep(max(1.0, sleep_s * 3))

        await browser.close()

    print(f"[OK] Finished. Output: {out_csv}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Fetch FII dividend history from StatusInvest.")
    ap.add_argument(
        "--tickers",
        default="data/raw/fundsexplorer/metadata/tickers_list.json",
        help="Path to tickers_list.json",
    )
    ap.add_argument(
        "--out",
        default="data/raw/fundsexplorer/metadata/statusinvest_dividends.csv",
        help="Output CSV path",
    )
    ap.add_argument(
        "--sleep",
        type=float,
        default=0.4,
        help="Sleep between requests (seconds).",
    )
    args = ap.parse_args()

    asyncio.run(run(Path(args.tickers), Path(args.out), args.sleep))


if __name__ == "__main__":
    main()

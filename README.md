# Real Estate Fund Cashflow Stability (FIIs)

This project analyzes the **stability and predictability** of monthly dividend distributions from Brazilian real estate funds (FIIs) using data from **2022 to present**.

Instead of focusing on headline yield, the goal is to answer a more decision-relevant question:

**How confident can an investor be that a fund will keep paying a consistent monthly distribution?**

## Approach

1. **Ingest** dividend history per ticker (StatusInvest endpoint via Playwright request API).
2. **Clean and normalize** raw payments into a monthly canonical dataset.
3. **Feature engineering** with time-aware metrics (lags, rolling mean/volatility, cut frequency, clipped log-changes).
4. **Regime modeling** using a per-fund **3-state Gaussian Hidden Markov Model (HMM)** to classify cashflow regimes:
   - **Stress** (negative or weak changes)
   - **Stable** (mean closest to zero)
   - **Growth** (positive changes)
5. **Stability Score** aggregating regime statistics (frequency, duration, persistence, severity).

Outputs are designed to feed **Power BI dashboards** for non-technical stakeholders.

## Repository structure

- `src/ingest/` – data collection scripts  
- `src/clean/` – cleaning and monthly normalization  
- `src/model/` – HMM fitting and regime outputs  
- `sql/` – DuckDB SQL feature layer and score tables  
- `data/` – (ignored) raw / clean / model artifacts  
- `reports/powerbi/` – Power BI deliverables (ignored)

## Data

Raw data is not committed. The pipeline generates:
- `data/clean/distributions_monthly.parquet`
- `data/model/hmm_states.parquet`
- `data/model/hmm_summary.parquet`

## Quickstart

Create environment and install dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium

Run data ingestion:

python src/ingest/get_data_statusinvest.py \
  --tickers data/raw/fundsexplorer/metadata/tickers_list.json \
  --out data/raw/fundsexplorer/metadata/statusinvest_dividends.csv

Clean and normalize monthly distributions:

python src/clean/clean_and_transform.py \
  --input data/raw/fundsexplorer/metadata/statusinvest_dividends.csv \
  --out data/clean/distributions_monthly.parquet \
  --start 2022-01-01

Build features and scores in DuckDB (via DBeaver or CLI):

sql/01_load_clean_distributions.sql

sql/02_build_fund_monthly_features.sql

sql/03_build_macro_monthly.sql

sql/04_build_fund_monthly_with_macro.sql

sql/05_build_hmm_stability_score.sql

Fit HMM regime models:

python src/model/fit_hmm.py --db duckdb.db --table fund_monthly_features --min_obs 30

This project emphasizes decision-oriented analytics, interpretability, and time-aware modeling. The focus is on downside risk and predictability rather than return maximization, reflecting how real investment decisions are made under uncertainty.
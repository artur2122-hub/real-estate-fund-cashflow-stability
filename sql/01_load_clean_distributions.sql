CREATE OR REPLACE TABLE clean_distributions_monthly AS
SELECT
  ticker::VARCHAR AS ticker,
  month::DATE AS month,
  dividend::DOUBLE AS dividend,
  n_payments::INTEGER AS n_payments,
  min_pay_date::DATE AS min_pay_date,
  max_pay_date::DATE AS max_pay_date
FROM read_parquet('data/clean/distributions_monthly.parquet');
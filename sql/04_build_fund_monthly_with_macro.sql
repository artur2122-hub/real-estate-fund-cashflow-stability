CREATE OR REPLACE TABLE fund_monthly_with_macro AS
SELECT
  f.*,
  m.selic_rate,
  m.ipca_mom,
  m.ipca_12m
FROM fund_monthly_features f
LEFT JOIN macro_monthly m
  ON f.month = m.month;

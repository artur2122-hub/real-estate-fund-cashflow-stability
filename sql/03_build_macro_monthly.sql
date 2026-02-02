CREATE OR REPLACE TABLE macro_monthly AS
SELECT
    DATE_TRUNC('month', month)::DATE AS month,
    selic_rate,
    ipca_mom,
    ipca_12m
FROM raw_macro_source
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY DATE_TRUNC('month', month)
    ORDER BY month DESC
) = 1;

CREATE OR REPLACE TABLE fund_monthly_features AS
WITH base AS (
	SELECT
		ticker,
		month,
		dividend,
		n_payments,
		
		LAG(dividend) OVER w AS dividend_lag1,
		
		LN(dividend + 1e-6) AS ln_dividend,
		
		LN(LAG(dividend) OVER w + 1e-6) AS ln_dividend_lag1
	FROM clean_distributions_monthly
	WINDOW w AS (PARTITION BY ticker ORDER BY month)
),
chg AS (
	SELECT *,
	(ln_dividend - ln_dividend_lag1) AS y_log_change_raw,
	
	CASE 
		WHEN dividend_lag1 IS NULL THEN NULL
		WHEN dividend < dividend_lag1 THEN 1
		ELSE 0
	END AS cut_flag,
	
	CASE WHEN dividend > 0 THEN 1 ELSE 0 END AS paid_flag	
	FROM base

),
roll AS (
	SELECT 
		*,
		AVG(dividend) OVER w6 AS roll_mean_6m,
		STDDEV_SAMP(dividend) OVER w6 AS roll_vol_6m,
		AVG(dividend) OVER w12 AS roll_mean_12m,
		STDDEV_SAMP(dividend) OVER AS w12 roll_vol_12m,
		SUM(cut_flag) OVER w12 cuts_last_12m,
		AVG(cut_flag) OVER w12 cut_rate_12m
	FROM chg
	WINDOW
		w6  AS (PARTITION BY ticker ORDER BY month ROWS BETWEEN 5 PRECEDING AND CURRENT ROW),
    	w12 AS (PARTITION BY ticker ORDER BY month ROWS BETWEEN 11 PRECEDING AND CURRENT ROW)

),
q AS(
	SELECT 
		ticker,
		quantile_cont(y_log_change_raw, 0.01) AS p01,
		quantile_cont(y_log_change_raw, 0.99) AS p99
	FROM roll
	WHERE y_log_change_raw IS NOT NULL AND isfinite(y_log_change_raw)
	GROUP BY 1
),
final AS (
	SELECT 
		r.*,
		q.p01,
		q.p99,
		CASE
			WHEN r.y_log_change_raw IS NULL OR NOT isfinite(r.y_log_change_raw) THEN NULL
			WHEN r.y_log_change_raw < q.p01 THEN q.p01
      		WHEN r.y_log_change_raw > q.p99 THEN q.p99
      		ELSE r.y_log_change_raw
		END AS y_log_change_stable
	FROM roll r
  	LEFT JOIN q USING (ticker)
)
SELECT 
	ticker,
	month,
	dividend,
	n_payments,
	paid_flag,
	dividend_lag1,
	y_log_change_raw,
	y_log_change_stable,
	cut_flag,
	roll_mean_6m,
	roll_vol_6m,
	cuts_last_12m,
	cut_rate_12m
FROM final;


--- Check Shape
SELECT 
	COUNT(*) AS rows,
	COUNT(DISTINCT ticker) AS tickers,
	MIN(month) AS min_month,
	MAX(month) AS max_month
FROM fund_monthly_features;

--- Any weird log values?
SELECT 
	SUM(CASE WHEN y_log_change_raw IS NULL THEN 1 ELSE 0 END) AS null_y,
	SUM(CASE WHEN NOT isfinite(y_log_change_raw) THEN 1 ELSE 0 END) AS nonfinite_y,
	SUM(CASE WHEN y_log_change_raw != y_log_change_stable THEN 1 ELSE 0 END) AS clipped_rows
FROM fund_monthly_features;

--- Distribution of months per fund
SELECT 
	MIN(cnt) AS min_months,
	APPROX_QUANTILE(cnt, 0.5) AS median_months,
	MAX(cnt) AS max_months
FROM (
	SELECT ticker, COUNT(*) cnt
	FROM fund_monthly_features
	GROUP BY 1
);








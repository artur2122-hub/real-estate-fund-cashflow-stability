-- 05_build_hmm_stability_score.sql
CREATE OR REPLACE TABLE hmm_stability_score AS
WITH vol_ref AS (
    SELECT
        APPROX_QUANTILE(vol_stress, 0.5) AS vol_median
    FROM hmm_summary
    WHERE vol_stress IS NOT NULL
)
SELECT
    h.ticker,
    h.frac_stress,
    h.avg_stress_duration,
    h.p_ss,
    h.vol_stress,

    -- normalized components
    LEAST(1.0, GREATEST(0.0, h.frac_stress))                 AS s_freq,
    LEAST(1.0, h.avg_stress_duration / 6.0)                  AS s_duration,
    LEAST(1.0, GREATEST(0.0, h.p_ss))                        AS s_persistence,
    LEAST(1.0, COALESCE(h.vol_stress, 0.0) / NULLIF(v.vol_median, 0.0)) AS s_severity,

    -- instability index
    (
        0.35 * LEAST(1.0, GREATEST(0.0, h.frac_stress)) +
        0.25 * LEAST(1.0, h.avg_stress_duration / 6.0) +
        0.15 * LEAST(1.0, GREATEST(0.0, h.p_ss)) +
        0.25 * LEAST(1.0, COALESCE(h.vol_stress, 0.0) / NULLIF(v.vol_median, 0.0))
    ) AS instability_index,

    -- final score
    1.0 -
    (
        0.35 * LEAST(1.0, GREATEST(0.0, h.frac_stress)) +
        0.25 * LEAST(1.0, h.avg_stress_duration / 6.0) +
        0.15 * LEAST(1.0, GREATEST(0.0, h.p_ss)) +
        0.25 * LEAST(1.0, COALESCE(h.vol_stress, 0.0) / NULLIF(v.vol_median, 0.0))
    ) AS stability_score

FROM hmm_summary h
CROSS JOIN vol_ref v;



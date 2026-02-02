#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM


@dataclass
class FitResult:
    model: GaussianHMM
    loglik: float
    state_order: np.ndarray  # maps old state -> new ranked state (0=stress, 1=stable, 2=growth)


def relabel_states(model: GaussianHMM) -> np.ndarray:
    """
    Robust relabeling for 3-state model:
      - stable: mean closest to 0
      - stress: most negative mean
      - growth: most positive mean

    Returns order[old_state] = new_state (0/1/2).
    Falls back to mean-ascending order if labels collide.
    """
    means = model.means_.reshape(-1)

    stable_old = int(np.argmin(np.abs(means)))
    stress_old = int(np.argmin(means))
    growth_old = int(np.argmax(means))

    # Rare edge case: if stable is same as stress or growth (degenerate), fallback.
    if len({stable_old, stress_old, growth_old}) < len(means):
        ranked = np.argsort(means)  # ascending
        order = np.empty_like(ranked)
        for new_state, old_state in enumerate(ranked):
            order[old_state] = new_state
        return order

    order = np.zeros_like(means, dtype=int)
    order[stress_old] = 0
    order[stable_old] = 1
    order[growth_old] = 2
    return order


def fit_one_ticker(
    x: np.ndarray,
    n_states: int,
    n_restarts: int,
    random_seed: int,
) -> FitResult | None:
    """
    Fit multiple HMMs and keep the best one by log-likelihood.
    x must be shape (T, 1) float64 and contain no NaNs.
    """
    best: FitResult | None = None

    # hmmlearn is sensitive to initialization. Random restarts help a lot.
    for r in range(n_restarts):
        seed = random_seed + r * 1009
        model = GaussianHMM(
            n_components=n_states,
            covariance_type="diag",
            n_iter=300,
            tol=1e-2,
            random_state=seed,
            init_params="stmc",  # startprob, transmat, means, covars
            params="stmc",
            min_covar=1e-4,
        )

        try:
            model.fit(x)
            loglik = float(model.score(x))
        except Exception:
            continue

        # Relabel states for comparability (stress, stable, growth)
        order = relabel_states(model)

        # Basic sanity: avoid degenerate solutions where one state gets ~all mass
        try:
            z = model.predict(x)
            counts = np.bincount(z, minlength=n_states)
            frac_max = counts.max() / counts.sum()
            if frac_max > 0.995:
                continue
        except Exception:
            continue

        if (best is None) or (loglik > best.loglik):
            best = FitResult(model=model, loglik=loglik, state_order=order)

    return best


def compute_durations(states: np.ndarray) -> dict[int, list[int]]:
    """
    Run-length encoding durations for each state.
    Returns dict: state -> list of run lengths.
    """
    durations: dict[int, list[int]] = {int(s): [] for s in np.unique(states)}
    if len(states) == 0:
        return durations

    cur = int(states[0])
    run = 1
    for s in states[1:]:
        s = int(s)
        if s == cur:
            run += 1
        else:
            durations.setdefault(cur, []).append(run)
            cur = s
            run = 1
    durations.setdefault(cur, []).append(run)
    return durations


def main() -> None:
    ap = argparse.ArgumentParser(description="Fit per-ticker 3-state Gaussian HMM on dividend log-changes.")
    ap.add_argument("--db", default="duckdb.db", help="Path to DuckDB database")
    ap.add_argument("--table", default="fund_monthly_features", help="Input feature table in DuckDB")
    ap.add_argument("--outdir", default="data/model", help="Output folder for parquet exports")
    ap.add_argument("--min_obs", type=int, default=30, help="Minimum observations per ticker to fit HMM")
    ap.add_argument("--states", type=int, default=3, help="Number of hidden states (must be 3 for this pipeline)")
    ap.add_argument("--restarts", type=int, default=20, help="Random restarts per ticker")
    ap.add_argument("--seed", type=int, default=42, help="Base random seed")
    args = ap.parse_args()

    # This pipeline is defined around 3 interpretable regimes.
    if args.states != 3:
        raise ValueError("This pipeline assumes --states 3 (stress/stable/growth).")

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(args.db)

    # Get tickers that have enough observations
    tickers_df = con.execute(
        f"""
        SELECT ticker, COUNT(*) AS n
        FROM {args.table}
        WHERE y_log_change_stable IS NOT NULL AND isfinite(y_log_change_stable)
        GROUP BY 1
        HAVING COUNT(*) >= {args.min_obs}
        ORDER BY 1
        """
    ).fetchdf()

    tickers = tickers_df["ticker"].tolist()
    print(f"[INFO] Eligible tickers (n>= {args.min_obs}): {len(tickers)}")

    all_states_rows = []
    all_summary_rows = []

    for i, ticker in enumerate(tickers, 1):
        df = con.execute(
            f"""
            SELECT
              ticker,
              month,
              y_log_change_raw,
              y_log_change_stable
            FROM {args.table}
            WHERE ticker = ?
              AND y_log_change_stable IS NOT NULL
              AND isfinite(y_log_change_stable)
            ORDER BY month
            """,
            [ticker],
        ).fetchdf()

        x = df["y_log_change_stable"].astype("float64").to_numpy().reshape(-1, 1)
        if x.shape[0] < args.min_obs:
            continue

        fit = fit_one_ticker(
            x=x,
            n_states=args.states,
            n_restarts=args.restarts,
            random_seed=args.seed + i * 13,
        )
        if fit is None:
            continue

        model = fit.model
        order = fit.state_order  # old -> ranked

        # Capture convergence metadata (useful for QA / filtering)
        converged = bool(getattr(model.monitor_, "converged", False))
        n_iter = int(getattr(model.monitor_, "iter", -1))

        # Posterior state probabilities (gamma) and Viterbi path
        post = model.predict_proba(x)  # (T, K) in old labeling
        z = model.predict(x)           # (T,) old labeling

        # Relabel to ranked states for output comparability
        z_ranked = np.array([order[s] for s in z], dtype=int)
        post_ranked = np.zeros_like(post)
        for old_s in range(args.states):
            post_ranked[:, order[old_s]] = post[:, old_s]

        # Regime summary
        durations = compute_durations(z_ranked)
        stress_state = 0  # by construction

        frac_stress = float((z_ranked == stress_state).mean())
        stress_runs = durations.get(stress_state, [])
        avg_stress_dur = float(np.mean(stress_runs)) if len(stress_runs) else 0.0
        max_stress_dur = int(np.max(stress_runs)) if len(stress_runs) else 0

        means_old = model.means_.reshape(-1)
        vars_old = np.array(
            [np.diag(c)[0] if c.ndim == 2 else c[0] for c in model.covars_],
            dtype=float,
        )

        means_ranked = np.zeros(args.states)
        vols_ranked = np.zeros(args.states)
        for old_s in range(args.states):
            new_s = order[old_s]
            means_ranked[new_s] = means_old[old_s]
            vols_ranked[new_s] = float(np.sqrt(vars_old[old_s]))

        # Transition matrix in ranked labels
        A_old = model.transmat_
        A_ranked = np.zeros_like(A_old)
        for i_old in range(args.states):
            for j_old in range(args.states):
                A_ranked[order[i_old], order[j_old]] = A_old[i_old, j_old]

        all_summary_rows.append(
            {
                "ticker": ticker,
                "n_obs": int(x.shape[0]),
                "loglik": float(fit.loglik),
                "converged": converged,
                "n_iter": n_iter,
                "frac_stress": frac_stress,
                "avg_stress_duration": avg_stress_dur,
                "max_stress_duration": max_stress_dur,
                "mu_stress": float(means_ranked[0]),
                "mu_stable": float(means_ranked[1]),
                "mu_growth": float(means_ranked[2]),
                "vol_stress": float(vols_ranked[0]),
                "vol_stable": float(vols_ranked[1]),
                "vol_growth": float(vols_ranked[2]),
                "p_ss": float(A_ranked[0, 0]),
                "p_sn": float(A_ranked[0, 1]),
                "p_sg": float(A_ranked[0, 2]),
                "p_ns": float(A_ranked[1, 0]),
                "p_nn": float(A_ranked[1, 1]),
                "p_ng": float(A_ranked[1, 2]),
                "p_gs": float(A_ranked[2, 0]),
                "p_gn": float(A_ranked[2, 1]),
                "p_gg": float(A_ranked[2, 2]),
            }
        )

        # Month-level output
        out = pd.DataFrame(
            {
                "ticker": df["ticker"],
                "month": df["month"],
                "y_log_change_raw": df["y_log_change_raw"],
                "y_log_change_stable": df["y_log_change_stable"],
                "state": z_ranked,
                "p_stress": post_ranked[:, 0],
                "p_stable": post_ranked[:, 1],
                "p_growth": post_ranked[:, 2],
            }
        )
        all_states_rows.append(out)

        if i % 50 == 0:
            print(f"[INFO] fitted {i}/{len(tickers)} tickers...")

    if not all_states_rows:
        raise RuntimeError("No tickers were successfully fit. Check input table and min_obs.")

    states_df = pd.concat(all_states_rows, ignore_index=True)
    summary_df = (
        pd.DataFrame(all_summary_rows)
        .sort_values(["frac_stress", "avg_stress_duration"], ascending=False)
        .reset_index(drop=True)
    )

    # Write parquet exports
    states_path = outdir / "hmm_states.parquet"
    summary_path = outdir / "hmm_summary.parquet"
    states_df.to_parquet(states_path, index=False)
    summary_df.to_parquet(summary_path, index=False)

    # Materialize tables from Parquet (avoids pandas dtype edge cases)
    con.execute("CREATE OR REPLACE TABLE hmm_states AS SELECT * FROM read_parquet(?)", [str(states_path.resolve())])
    con.execute("CREATE OR REPLACE TABLE hmm_summary AS SELECT * FROM read_parquet(?)", [str(summary_path.resolve())])

    print(f"[OK] wrote {states_path} and {summary_path}")
    print(con.execute("SELECT COUNT(*) AS rows, COUNT(DISTINCT ticker) AS tickers FROM hmm_states").fetchdf())
    print(con.execute("SELECT COUNT(*) AS tickers FROM hmm_summary").fetchdf())


if __name__ == "__main__":
    main()

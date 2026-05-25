"""
Anomaly detection for month-over-month balance swings.

For each account we look at the historical month-over-month percent change
and flag the current period if it lies outside what's normal for that account.

Two signals, combined into an `is_anomaly` flag:
  1. Z-score of current MoM change vs. that account's historical MoM mean/std
  2. IsolationForest trained on (mom_pct, abs_mom_pct) across all account-months,
     which catches multivariate weirdness the per-account z-score misses.

Designed to fail gracefully: if an account has < 3 historical points we skip
the z-score and rely on the IsolationForest only.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest


@dataclass
class AnomalyConfig:
    z_threshold: float = 2.5            # |z| above this is suspicious
    contamination: float = 0.05         # IF: expected % of anomalies
    random_state: int = 42


def _mom_pct_change(group: pd.DataFrame) -> pd.DataFrame:
    g = group.sort_values("period").copy()
    g["prior_balance"] = g["gl_balance"].shift(1)
    g["mom_change"]    = g["gl_balance"] - g["prior_balance"]
    g["mom_pct"]       = g["mom_change"] / g["prior_balance"].replace(0, np.nan)
    return g


def detect_anomalies(
    historical_df: pd.DataFrame,
    current_gl_df: pd.DataFrame,
    config: AnomalyConfig | None = None,
) -> pd.DataFrame:
    """
    Returns a per-account anomaly table for the current period with columns:
        account_id, account_name, prior_balance, current_balance, mom_change,
        mom_pct, z_score, isolation_flag, is_anomaly, anomaly_reason
    """
    config = config or AnomalyConfig()

    # Build a combined history including the current period so MoM is computed
    current = current_gl_df[["period", "account_id", "account_name",
                             "account_type", "gl_balance"]]
    full = pd.concat([historical_df, current], ignore_index=True)
    full = full.sort_values(["account_id", "period"])

    with_mom = (
        full.groupby("account_id", group_keys=False)
            .apply(_mom_pct_change, include_groups=False)
    )
    # group_keys=False + include_groups=False drops account_id; re-merge it
    with_mom = full[["account_id", "account_name", "period"]].join(
        with_mom[["gl_balance", "prior_balance", "mom_change", "mom_pct"]]
    )

    # Per-account z-score using *historical only* (exclude current period)
    current_period = current_gl_df["period"].iloc[0]
    hist_only = with_mom[with_mom["period"] != current_period]

    stats = hist_only.groupby("account_id")["mom_pct"].agg(["mean", "std", "count"])
    stats = stats.rename(columns={"mean": "mom_mean", "std": "mom_std", "count": "mom_n"})

    current_rows = with_mom[with_mom["period"] == current_period].merge(
        stats, on="account_id", how="left"
    )

    current_rows["z_score"] = np.where(
        (current_rows["mom_n"] >= 3) & (current_rows["mom_std"] > 0),
        (current_rows["mom_pct"] - current_rows["mom_mean"]) / current_rows["mom_std"],
        np.nan,
    )

    # IsolationForest over all account-month MoM observations
    feature_df = with_mom.dropna(subset=["mom_pct"]).copy()
    feature_df["abs_mom_pct"] = feature_df["mom_pct"].abs()
    if len(feature_df) >= 10:
        iso = IsolationForest(
            contamination=config.contamination,
            random_state=config.random_state,
        )
        feature_df["iso_pred"] = iso.fit_predict(feature_df[["mom_pct", "abs_mom_pct"]])
        # -1 = anomaly in sklearn
        iso_flags = feature_df[feature_df["period"] == current_period][
            ["account_id", "iso_pred"]
        ]
        current_rows = current_rows.merge(iso_flags, on="account_id", how="left")
    else:
        current_rows["iso_pred"] = 1

    current_rows["isolation_flag"] = current_rows["iso_pred"] == -1
    current_rows["z_anomaly"] = current_rows["z_score"].abs() >= config.z_threshold

    current_rows["is_anomaly"] = current_rows["z_anomaly"].fillna(False) | current_rows["isolation_flag"]
    current_rows["anomaly_reason"] = current_rows.apply(_reason, axis=1)

    return current_rows.rename(columns={"gl_balance": "current_balance"})[[
        "account_id", "account_name", "prior_balance", "current_balance",
        "mom_change", "mom_pct", "z_score", "isolation_flag",
        "is_anomaly", "anomaly_reason",
    ]].sort_values(["is_anomaly", "z_score"], ascending=[False, False]).reset_index(drop=True)


def _reason(row: pd.Series) -> str:
    if not row["is_anomaly"]:
        return "Within normal range"
    parts = []
    if pd.notna(row["z_score"]) and abs(row["z_score"]) >= 2.5:
        direction = "spike" if row["z_score"] > 0 else "drop"
        parts.append(f"{direction} of {row['mom_pct']*100:+.1f}% (z={row['z_score']:.2f})")
    if row["isolation_flag"]:
        parts.append("flagged by IsolationForest")
    return "; ".join(parts) or "Outlier signal detected"

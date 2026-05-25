"""
Reconciliation engine.

Joins GL to sub-ledger / bank balances per account, computes variances,
and classifies each account as Matched / Warning / Exception based on
configurable absolute-dollar and percentage thresholds.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class ReconConfig:
    """Variance thresholds. Either condition triggers an Exception."""
    abs_threshold: float = 100.0      # dollar variance >= this -> exception
    pct_threshold: float = 0.005      # |variance| / |gl_balance| >= 0.5%
    warning_abs:   float = 10.0       # smaller diffs flagged as warnings


def reconcile(
    gl_df: pd.DataFrame,
    sub_df: pd.DataFrame,
    config: ReconConfig | None = None,
) -> pd.DataFrame:
    """
    Returns a per-account reconciliation table with columns:
        account_id, account_name, account_type, gl_balance,
        subledger_balance, variance, abs_variance, variance_pct,
        source_system, status, status_reason
    """
    config = config or ReconConfig()

    merged = gl_df.merge(
        sub_df[["account_id", "subledger_balance", "source_system"]],
        on="account_id",
        how="left",
        suffixes=("_gl", "_sub"),
    )

    # Accounts with no sub-ledger (equity, retained earnings) just stay null
    merged["variance"]     = merged["subledger_balance"] - merged["gl_balance"]
    merged["abs_variance"] = merged["variance"].abs()
    merged["variance_pct"] = (
        merged["variance"] / merged["gl_balance"].replace(0, pd.NA)
    ).abs()

    merged["status"] = merged.apply(lambda r: _classify(r, config), axis=1)
    merged["status_reason"] = merged.apply(lambda r: _reason(r, config), axis=1)

    cols = [
        "account_id", "account_name", "account_type",
        "gl_balance", "subledger_balance", "variance",
        "abs_variance", "variance_pct",
        "source_system_sub", "status", "status_reason",
    ]
    merged = merged.rename(columns={"source_system_sub": "source_system"})
    cols = [c if c != "source_system_sub" else "source_system" for c in cols]
    return merged[cols].sort_values(
        ["status", "abs_variance"], ascending=[True, False]
    ).reset_index(drop=True)


def _classify(row: pd.Series, cfg: ReconConfig) -> str:
    if pd.isna(row["subledger_balance"]):
        return "No Sub-Ledger"
    abs_v, pct_v = row["abs_variance"], row["variance_pct"]
    if abs_v == 0:
        return "Matched"
    if abs_v >= cfg.abs_threshold or (pd.notna(pct_v) and pct_v >= cfg.pct_threshold):
        return "Exception"
    if abs_v >= cfg.warning_abs:
        return "Warning"
    return "Matched"


def _reason(row: pd.Series, cfg: ReconConfig) -> str:
    status = row["status"]
    if status == "Matched":
        return "Balances tie within tolerance"
    if status == "No Sub-Ledger":
        return "GL-only account; no reconciliation required"
    pct = row["variance_pct"]
    pct_str = f"{pct*100:.2f}%" if pd.notna(pct) else "n/a"
    sign = "GL > Sub" if row["variance"] < 0 else "Sub > GL"
    return (
        f"{sign} by ${row['abs_variance']:,.2f} "
        f"({pct_str}); thresholds ${cfg.abs_threshold:,.0f} / {cfg.pct_threshold*100:.2f}%"
    )


def summary_stats(recon_df: pd.DataFrame) -> dict:
    counts = recon_df["status"].value_counts().to_dict()
    return {
        "total_accounts":  len(recon_df),
        "matched":         counts.get("Matched", 0),
        "warnings":        counts.get("Warning", 0),
        "exceptions":      counts.get("Exception", 0),
        "no_subledger":    counts.get("No Sub-Ledger", 0),
        "total_abs_variance": float(recon_df["abs_variance"].sum(skipna=True)),
    }

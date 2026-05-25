"""
Generates realistic sample data for the month-end close automation:
- General Ledger (GL) balances per account
- Sub-ledger / bank statement balances per account
- 12 months of historical balances to power anomaly detection

A handful of intentional issues are seeded so the recon engine has
something to find:
  * Hard variances (GL vs sub-ledger mismatch)
  * Soft variances (small rounding differences under threshold)
  * Anomalous month-over-month swings
"""

from __future__ import annotations

import random
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

RNG = np.random.default_rng(42)
random.seed(42)

CHART_OF_ACCOUNTS = [
    ("1000", "Operating Cash - Main",           "Asset",     "bank"),
    ("1010", "Operating Cash - Payroll",        "Asset",     "bank"),
    ("1020", "Money Market Account",            "Asset",     "bank"),
    ("1100", "Accounts Receivable - Trade",     "Asset",     "subledger"),
    ("1110", "Accounts Receivable - Other",     "Asset",     "subledger"),
    ("1200", "Inventory - Finished Goods",      "Asset",     "subledger"),
    ("1210", "Inventory - Raw Materials",       "Asset",     "subledger"),
    ("1500", "Fixed Assets - Equipment",        "Asset",     "subledger"),
    ("1510", "Accumulated Depreciation",        "Asset",     "subledger"),
    ("2000", "Accounts Payable - Trade",        "Liability", "subledger"),
    ("2100", "Accrued Payroll",                 "Liability", "subledger"),
    ("2110", "Accrued Expenses",                "Liability", "subledger"),
    ("2200", "Credit Card Payable",             "Liability", "bank"),
    ("2500", "Notes Payable - Bank",            "Liability", "bank"),
    ("3000", "Common Stock",                    "Equity",    "none"),
    ("3100", "Retained Earnings",               "Equity",    "none"),
]


def _seasonal_balance(base: float, month: int) -> float:
    """Add gentle seasonality + small monthly drift so historicals look real."""
    seasonal = 1.0 + 0.08 * np.sin((month - 1) / 12 * 2 * np.pi)
    drift = 1.0 + (month - 6) * 0.005
    return base * seasonal * drift


def generate_historical_balances(close_date: date, months_back: int = 12) -> pd.DataFrame:
    """Generate prior-period GL balances for the anomaly detector to learn from."""
    rows = []
    for account_id, name, acct_type, _source in CHART_OF_ACCOUNTS:
        base = RNG.uniform(50_000, 2_000_000)
        if acct_type == "Liability":
            base = -base
        for m in range(months_back, 0, -1):
            year = close_date.year if close_date.month - m > 0 else close_date.year - 1
            month = (close_date.month - m) % 12 or 12
            noise = RNG.normal(1.0, 0.04)
            balance = round(_seasonal_balance(base, month) * noise, 2)
            rows.append({
                "period": f"{year}-{month:02d}",
                "account_id": account_id,
                "account_name": name,
                "account_type": acct_type,
                "gl_balance": balance,
            })
    return pd.DataFrame(rows)


def generate_current_period(historical: pd.DataFrame, close_date: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generate current-period GL and matching sub-ledger with seeded exceptions."""
    period = f"{close_date.year}-{close_date.month:02d}"

    last_period = historical["period"].max()
    prior = historical[historical["period"] == last_period].set_index("account_id")

    gl_rows, sub_rows = [], []

    # Indices we'll inject issues into so the demo always has findings
    accounts = [a[0] for a in CHART_OF_ACCOUNTS]
    hard_variance_accts = set(random.sample(accounts, 2))
    rounding_diff_accts  = set(random.sample(accounts, 2))
    anomaly_accts        = set(random.sample(accounts, 2))

    for account_id, name, acct_type, source in CHART_OF_ACCOUNTS:
        prior_bal = prior.loc[account_id, "gl_balance"]
        # Normal month-over-month change
        change_pct = RNG.normal(0.0, 0.03)

        # Seed: anomalous month-over-month swing
        if account_id in anomaly_accts:
            change_pct = RNG.choice([-0.45, 0.55])

        gl_balance = round(prior_bal * (1 + change_pct), 2)

        gl_rows.append({
            "period": period,
            "account_id": account_id,
            "account_name": name,
            "account_type": acct_type,
            "gl_balance": gl_balance,
            "source_system": "Oracle GL",
        })

        # Sub-ledger or bank — only for accounts that have one
        if source == "none":
            continue

        sub_balance = gl_balance
        # Seed: hard variance
        if account_id in hard_variance_accts:
            sub_balance = round(gl_balance + RNG.choice([-1, 1]) * RNG.uniform(5_000, 50_000), 2)
        # Seed: tiny rounding diff that should fall UNDER the threshold
        elif account_id in rounding_diff_accts:
            sub_balance = round(gl_balance + RNG.choice([-1, 1]) * RNG.uniform(0.01, 25), 2)

        sub_rows.append({
            "period": period,
            "account_id": account_id,
            "account_name": name,
            "source_system": "Bank Statement" if source == "bank" else "Sub-Ledger",
            "subledger_balance": sub_balance,
        })

    return pd.DataFrame(gl_rows), pd.DataFrame(sub_rows)


def write_sample_files(out_dir: Path, close_date: date) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    historical = generate_historical_balances(close_date, months_back=12)
    gl_current, sub_current = generate_current_period(historical, close_date)

    paths = {
        "historical": out_dir / "historical_gl.csv",
        "gl":         out_dir / "gl_current.csv",
        "subledger":  out_dir / "subledger_current.csv",
    }
    historical.to_csv(paths["historical"], index=False)
    gl_current.to_csv(paths["gl"], index=False)
    sub_current.to_csv(paths["subledger"], index=False)
    return paths


if __name__ == "__main__":
    paths = write_sample_files(Path("data"), date(2026, 4, 30))
    for label, p in paths.items():
        print(f"{label}: {p}")

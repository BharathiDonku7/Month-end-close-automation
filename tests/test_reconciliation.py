"""Tests for the reconciliation engine."""

from __future__ import annotations

import pandas as pd
import pytest

from src.reconciliation import ReconConfig, reconcile, summary_stats


@pytest.fixture
def base_gl():
    return pd.DataFrame([
        {"period": "2026-04", "account_id": "1000", "account_name": "Cash",
         "account_type": "Asset", "gl_balance": 100_000.00},
        {"period": "2026-04", "account_id": "2000", "account_name": "AP",
         "account_type": "Liability", "gl_balance": -50_000.00},
        {"period": "2026-04", "account_id": "3000", "account_name": "Equity",
         "account_type": "Equity", "gl_balance": 25_000.00},
    ])


def _sub(account_id: str, balance: float):
    return {"account_id": account_id, "subledger_balance": balance,
            "source_system": "Bank"}


def test_matched_when_balances_tie(base_gl):
    sub = pd.DataFrame([_sub("1000", 100_000.00), _sub("2000", -50_000.00)])
    out = reconcile(base_gl, sub, ReconConfig())
    assert out[out.account_id == "1000"]["status"].iloc[0] == "Matched"
    assert out[out.account_id == "2000"]["status"].iloc[0] == "Matched"


def test_exception_above_dollar_threshold(base_gl):
    sub = pd.DataFrame([_sub("1000", 100_500.00), _sub("2000", -50_000.00)])
    out = reconcile(base_gl, sub, ReconConfig(abs_threshold=100, pct_threshold=0.5))
    assert out[out.account_id == "1000"]["status"].iloc[0] == "Exception"


def test_exception_above_pct_threshold_even_if_small_dollars():
    gl = pd.DataFrame([{"period": "2026-04", "account_id": "X", "account_name": "Tiny",
                        "account_type": "Asset", "gl_balance": 1_000.00}])
    sub = pd.DataFrame([_sub("X", 1_050.00)])  # only $50 but 5%
    out = reconcile(gl, sub, ReconConfig(abs_threshold=1_000, pct_threshold=0.01))
    assert out["status"].iloc[0] == "Exception"


def test_warning_between_thresholds(base_gl):
    sub = pd.DataFrame([_sub("1000", 100_050.00), _sub("2000", -50_000.00)])
    # $50 diff: above warning_abs ($10) but below abs_threshold ($100) AND below 0.5%
    out = reconcile(base_gl, sub, ReconConfig(abs_threshold=100, pct_threshold=0.005, warning_abs=10))
    assert out[out.account_id == "1000"]["status"].iloc[0] == "Warning"


def test_no_subledger_status(base_gl):
    sub = pd.DataFrame([_sub("1000", 100_000.00), _sub("2000", -50_000.00)])
    out = reconcile(base_gl, sub, ReconConfig())
    # Equity (3000) has no sub-ledger row
    assert out[out.account_id == "3000"]["status"].iloc[0] == "No Sub-Ledger"


def test_summary_stats_counts(base_gl):
    sub = pd.DataFrame([_sub("1000", 105_000.00), _sub("2000", -50_000.00)])
    out = reconcile(base_gl, sub, ReconConfig())
    s = summary_stats(out)
    assert s["total_accounts"] == 3
    assert s["exceptions"] == 1
    assert s["matched"] == 1
    assert s["no_subledger"] == 1


def test_variance_pct_handles_zero_gl():
    gl = pd.DataFrame([{"period": "2026-04", "account_id": "Z", "account_name": "Zero",
                        "account_type": "Asset", "gl_balance": 0.00}])
    sub = pd.DataFrame([_sub("Z", 500.00)])
    out = reconcile(gl, sub, ReconConfig())
    # Should not blow up on divide-by-zero; pct will be NA
    assert pd.isna(out["variance_pct"].iloc[0])
    # Still exception via abs threshold
    assert out["status"].iloc[0] == "Exception"

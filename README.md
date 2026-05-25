# Month-End Close Automation

A Python toolkit that automates the financial month-end close: reconciling
General Ledger balances against sub-ledger / bank balances, computing
variances against configurable thresholds, and flagging unusual
month-over-month balance swings with ML-based anomaly detection.

Outputs a multi-tab Excel review package that an accountant can open and
sign off on directly.

## Why this exists

The typical month-end close at most companies is still a hand-rolled
process: download balances, paste into Excel, eyeball the variances,
chase down the ones that look weird. This project automates the parts a
machine can do better:

- **Tie-out**: every GL account joined to its source sub-ledger
- **Variance triage**: classify each account as Matched / Warning /
  Exception against a configurable threshold
- **Anomaly detection**: catch balances that didn't break a hard
  reconciliation rule but still look statistically unusual vs. their own
  history

## How it works

```
data/                        src/
├── historical_gl.csv  ───►  generate_sample_data.py   (demo data)
├── gl_current.csv     ───►  reconciliation.py         (GL vs sub-ledger)
└── subledger_current.csv ►  anomaly_detection.py      (IsolationForest + z-score)
                             report_writer.py          (formatted xlsx)
                             run_close.py              (CLI orchestrator)
                                       │
                                       ▼
                             output/close_report_YYYY-MM.xlsx
```

### Reconciliation logic

For each account in the GL, we join the corresponding sub-ledger /
bank balance and compute variance. An account is flagged **Exception**
if either:

- absolute variance ≥ `abs_threshold` (default $100), or
- |variance| / |balance| ≥ `pct_threshold` (default 0.5%)

Smaller diffs become **Warnings**; perfect ties become **Matched**.

### Anomaly detection

Two complementary signals, combined:

1. **Per-account z-score** of the current period's month-over-month %
   change vs. that account's prior 12-month mean & std.
2. **IsolationForest** trained on the (mom_pct, |mom_pct|) feature space
   across all account-months — catches multivariate outliers a single
   z-score misses.

An account is flagged when either signal fires.

## Running it

```bash
# Full demo with synthetic data
python -m src.run_close

# Use your own files in data/ (gl_current.csv, subledger_current.csv, historical_gl.csv)
python -m src.run_close --skip-sample --period 2026-04

# Tighten the variance rule
python -m src.run_close --abs-threshold 250 --pct-threshold 0.001
```

## Output

`output/close_report_YYYY-MM.xlsx` contains:

| Tab | Contents |
|---|---|
| Summary       | KPI counts (matched / warnings / exceptions) and total variance — built with live Excel formulas so reviewers can drill in |
| Reconciliation | Every account, color-coded by status |
| Exceptions    | Filtered view of only the things needing attention |
| Anomalies     | ML-flagged month-over-month outliers with z-score & IsolationForest verdict |
| Run Log       | Timestamp, inputs, thresholds — audit trail |

## Tech stack

- **pandas** for the data joins and variance math
- **scikit-learn** (IsolationForest) for the multivariate anomaly signal
- **openpyxl** for the formatted multi-tab Excel report (formulas, not
  hardcoded values)

## Project layout

```
month_end_close/
├── src/
│   ├── generate_sample_data.py   # Synthetic GL + sub-ledger w/ seeded issues
│   ├── reconciliation.py         # Variance engine + status classifier
│   ├── anomaly_detection.py      # IsolationForest + per-account z-score
│   ├── report_writer.py          # openpyxl multi-tab workbook
│   └── run_close.py              # CLI orchestrator
├── tests/
│   └── test_reconciliation.py    # Unit tests for the variance classifier
├── data/                          # Inputs (generated or your own)
└── output/                        # Generated close reports
```

## Tests

```bash
python -m pytest tests/ -v
```

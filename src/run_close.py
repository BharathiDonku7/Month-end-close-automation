"""
Month-end close orchestrator.

Usage:
    python -m src.run_close                          # full demo (sample data + run)
    python -m src.run_close --skip-sample            # use existing files in data/
    python -m src.run_close --period 2026-04         # set close period
    python -m src.run_close --abs-threshold 250      # tighten / loosen variance rule
"""

from __future__ import annotations

import argparse
import logging
from datetime import date
from pathlib import Path

import pandas as pd

from src.anomaly_detection import AnomalyConfig, detect_anomalies
from src.generate_sample_data import write_sample_files
from src.reconciliation import ReconConfig, reconcile, summary_stats
from src.report_writer import build_report

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("month_end_close")


def parse_period(s: str) -> date:
    year, month = s.split("-")
    return date(int(year), int(month), 28)  # day doesn't matter for the report


def parse_args():
    p = argparse.ArgumentParser(description="Month-end close automation")
    p.add_argument("--period", default="2026-04", help="Close period as YYYY-MM")
    p.add_argument("--data-dir", default="data", type=Path)
    p.add_argument("--output-dir", default="output", type=Path)
    p.add_argument("--skip-sample", action="store_true",
                   help="Skip generating sample data (use files already in data/)")
    p.add_argument("--abs-threshold", type=float, default=100.0)
    p.add_argument("--pct-threshold", type=float, default=0.005)
    p.add_argument("--z-threshold",   type=float, default=2.5)
    return p.parse_args()


def main():
    args = parse_args()
    close_date = parse_period(args.period)
    period_str = f"{close_date.year}-{close_date.month:02d}"

    # 1. Sample data (skip if user has their own in data/)
    if not args.skip_sample:
        log.info("Generating sample data for period %s", period_str)
        paths = write_sample_files(args.data_dir, close_date)
    else:
        paths = {
            "historical": args.data_dir / "historical_gl.csv",
            "gl":         args.data_dir / "gl_current.csv",
            "subledger":  args.data_dir / "subledger_current.csv",
        }

    log.info("Loading inputs from %s", args.data_dir)
    historical_df = pd.read_csv(paths["historical"])
    gl_df         = pd.read_csv(paths["gl"])
    sub_df        = pd.read_csv(paths["subledger"])

    # 2. Reconcile
    recon_cfg = ReconConfig(abs_threshold=args.abs_threshold, pct_threshold=args.pct_threshold)
    log.info("Reconciling %d GL accounts against %d sub-ledger accounts",
             len(gl_df), len(sub_df))
    recon_df = reconcile(gl_df, sub_df, recon_cfg)
    stats = summary_stats(recon_df)
    log.info("Reconciliation: %d matched | %d warnings | %d exceptions | $%s total |variance|",
             stats["matched"], stats["warnings"], stats["exceptions"],
             f"{stats['total_abs_variance']:,.2f}")

    # 3. Anomaly detection
    anomaly_cfg = AnomalyConfig(z_threshold=args.z_threshold)
    log.info("Running anomaly detection (z-threshold=%.1f, IsolationForest)", args.z_threshold)
    anomaly_df = detect_anomalies(historical_df, gl_df, anomaly_cfg)
    n_anom = int(anomaly_df["is_anomaly"].sum())
    log.info("Anomaly detection: %d / %d accounts flagged", n_anom, len(anomaly_df))

    # 4. Report
    output_path = args.output_dir / f"close_report_{period_str}.xlsx"
    config_repr = {
        "Abs. variance threshold ($)": args.abs_threshold,
        "Pct. variance threshold":     f"{args.pct_threshold*100:.2f}%",
        "Anomaly z-threshold":         args.z_threshold,
    }
    build_report(output_path, period_str, recon_df, anomaly_df, paths, config_repr)
    log.info("Wrote close report -> %s", output_path)

    return output_path


if __name__ == "__main__":
    main()

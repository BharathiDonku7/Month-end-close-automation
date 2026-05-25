"""
Excel report writer for the month-end close.

Produces a multi-tab workbook:
  Summary       - key counts and totals, with formulas
  Reconciliation - every account, color-coded by status
  Exceptions    - only exceptions and warnings, for reviewer focus
  Anomalies     - ML-flagged month-over-month outliers
  Run Log       - audit trail (timestamp, config, file inputs)
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.formatting.rule import CellIsRule


# Color palette - calm, professional, prints fine in B&W
FILL_HEADER    = PatternFill("solid", start_color="1F4E78")  # navy
FILL_MATCHED   = PatternFill("solid", start_color="E2EFDA")  # light green
FILL_WARNING   = PatternFill("solid", start_color="FFF2CC")  # light amber
FILL_EXCEPTION = PatternFill("solid", start_color="FCE4D6")  # light red
FILL_NEUTRAL   = PatternFill("solid", start_color="F2F2F2")  # light grey

FONT_HEADER = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
FONT_TITLE  = Font(name="Calibri", size=16, bold=True, color="1F4E78")
FONT_BODY   = Font(name="Calibri", size=10)

THIN_BORDER = Border(
    left=Side(style="thin", color="BFBFBF"),
    right=Side(style="thin", color="BFBFBF"),
    top=Side(style="thin", color="BFBFBF"),
    bottom=Side(style="thin", color="BFBFBF"),
)

CURRENCY_FMT = '$#,##0.00;($#,##0.00);"-"'
PCT_FMT      = '0.00%;(0.00%);"-"'


def _style_header_row(ws, row: int, n_cols: int):
    for c in range(1, n_cols + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER
    ws.row_dimensions[row].height = 28


def _autosize(ws, df: pd.DataFrame, start_col: int = 1):
    for i, col in enumerate(df.columns):
        max_len = max(
            [len(str(col))] + [len(str(v)) for v in df[col].astype(str).head(50)]
        )
        ws.column_dimensions[get_column_letter(start_col + i)].width = min(max_len + 3, 40)


def _write_dataframe(ws, df: pd.DataFrame, start_row: int = 1):
    # Headers
    for c, col in enumerate(df.columns, start=1):
        ws.cell(row=start_row, column=c, value=col)
    _style_header_row(ws, start_row, len(df.columns))

    # Body
    for r, (_, row) in enumerate(df.iterrows(), start=start_row + 1):
        for c, col in enumerate(df.columns, start=1):
            val = row[col]
            if pd.isna(val):
                val = None
            cell = ws.cell(row=r, column=c, value=val)
            cell.font = FONT_BODY
            cell.border = THIN_BORDER
            cell.alignment = Alignment(vertical="center")

    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)


def _apply_status_fill(ws, df: pd.DataFrame, status_col: str, start_row: int = 2):
    if status_col not in df.columns:
        return
    status_idx = list(df.columns).index(status_col) + 1
    for r in range(start_row, start_row + len(df)):
        status_val = ws.cell(row=r, column=status_idx).value
        fill = {
            "Matched":       FILL_MATCHED,
            "Warning":       FILL_WARNING,
            "Exception":     FILL_EXCEPTION,
            "No Sub-Ledger": FILL_NEUTRAL,
        }.get(status_val)
        if fill:
            for c in range(1, len(df.columns) + 1):
                ws.cell(row=r, column=c).fill = fill


def _format_money_pct_columns(ws, df: pd.DataFrame, start_row: int = 2):
    money_cols = {"gl_balance", "subledger_balance", "variance", "abs_variance",
                  "prior_balance", "current_balance", "mom_change"}
    pct_cols   = {"variance_pct", "mom_pct"}
    for c, col in enumerate(df.columns, start=1):
        col_letter = get_column_letter(c)
        if col in money_cols:
            for r in range(start_row, start_row + len(df)):
                ws[f"{col_letter}{r}"].number_format = CURRENCY_FMT
        elif col in pct_cols:
            for r in range(start_row, start_row + len(df)):
                ws[f"{col_letter}{r}"].number_format = PCT_FMT


def write_summary_sheet(ws, period: str, recon_df: pd.DataFrame, anomaly_df: pd.DataFrame):
    ws["A1"] = f"Month-End Close — {period}"
    ws["A1"].font = FONT_TITLE
    ws.merge_cells("A1:D1")

    ws["A2"] = f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    ws["A2"].font = Font(name="Calibri", size=9, italic=True, color="595959")
    ws.merge_cells("A2:D2")

    # Reconciliation KPIs - use formulas so reviewers can drill in
    ws["A4"] = "Reconciliation Summary"
    ws["A4"].font = Font(name="Calibri", size=12, bold=True)

    rows = [
        ("Total Accounts",             f'=COUNTA(Reconciliation!A2:A{len(recon_df)+1})'),
        ("Matched",                    f'=COUNTIF(Reconciliation!J2:J{len(recon_df)+1},"Matched")'),
        ("Warnings",                   f'=COUNTIF(Reconciliation!J2:J{len(recon_df)+1},"Warning")'),
        ("Exceptions",                 f'=COUNTIF(Reconciliation!J2:J{len(recon_df)+1},"Exception")'),
        ("No Sub-Ledger (info only)",  f'=COUNTIF(Reconciliation!J2:J{len(recon_df)+1},"No Sub-Ledger")'),
        ("Total Absolute Variance",    f'=SUM(Reconciliation!G2:G{len(recon_df)+1})'),
    ]
    for i, (label, formula) in enumerate(rows, start=5):
        ws.cell(row=i, column=1, value=label).font = Font(name="Calibri", size=10, bold=True)
        cell = ws.cell(row=i, column=2, value=formula)
        cell.font = FONT_BODY
        if "Variance" in label:
            cell.number_format = CURRENCY_FMT

    # Anomaly summary
    base = 5 + len(rows) + 2
    ws.cell(row=base, column=1, value="Anomaly Detection Summary").font = Font(name="Calibri", size=12, bold=True)
    anomaly_rows = [
        ("Accounts Reviewed",   f'=COUNTA(Anomalies!A2:A{len(anomaly_df)+1})'),
        ("Anomalies Flagged",   f'=COUNTIF(Anomalies!I2:I{len(anomaly_df)+1},TRUE)'),
    ]
    for i, (label, formula) in enumerate(anomaly_rows, start=base + 1):
        ws.cell(row=i, column=1, value=label).font = Font(name="Calibri", size=10, bold=True)
        ws.cell(row=i, column=2, value=formula).font = FONT_BODY

    ws.column_dimensions["A"].width = 35
    ws.column_dimensions["B"].width = 20


def write_run_log(ws, period: str, inputs: dict, config_repr: dict):
    ws["A1"] = "Run Log"
    ws["A1"].font = FONT_TITLE

    entries = [
        ("Period",            period),
        ("Run timestamp",     datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("GL input",          str(inputs.get("gl"))),
        ("Sub-ledger input",  str(inputs.get("subledger"))),
        ("Historical input",  str(inputs.get("historical"))),
    ]
    for label, value in config_repr.items():
        entries.append((label, str(value)))

    for i, (label, value) in enumerate(entries, start=3):
        ws.cell(row=i, column=1, value=label).font = Font(name="Calibri", size=10, bold=True)
        ws.cell(row=i, column=2, value=value).font = FONT_BODY

    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 80


def build_report(
    output_path: Path,
    period: str,
    recon_df: pd.DataFrame,
    anomaly_df: pd.DataFrame,
    inputs: dict,
    config_repr: dict,
) -> Path:
    wb = Workbook()

    summary_ws = wb.active
    summary_ws.title = "Summary"

    recon_ws = wb.create_sheet("Reconciliation")
    _write_dataframe(recon_ws, recon_df)
    _autosize(recon_ws, recon_df)
    _apply_status_fill(recon_ws, recon_df, status_col="status")
    _format_money_pct_columns(recon_ws, recon_df)

    exceptions = recon_df[recon_df["status"].isin(["Exception", "Warning"])].reset_index(drop=True)
    exc_ws = wb.create_sheet("Exceptions")
    if len(exceptions):
        _write_dataframe(exc_ws, exceptions)
        _autosize(exc_ws, exceptions)
        _apply_status_fill(exc_ws, exceptions, status_col="status")
        _format_money_pct_columns(exc_ws, exceptions)
    else:
        exc_ws["A1"] = "No exceptions — all reconciliations within tolerance."
        exc_ws["A1"].font = Font(name="Calibri", size=12, bold=True, color="548235")

    anom_ws = wb.create_sheet("Anomalies")
    _write_dataframe(anom_ws, anomaly_df)
    _autosize(anom_ws, anomaly_df)
    _format_money_pct_columns(anom_ws, anomaly_df)
    # Highlight anomalous rows
    if "is_anomaly" in anomaly_df.columns:
        anomaly_col = list(anomaly_df.columns).index("is_anomaly") + 1
        for r in range(2, len(anomaly_df) + 2):
            if anom_ws.cell(row=r, column=anomaly_col).value is True:
                for c in range(1, len(anomaly_df.columns) + 1):
                    anom_ws.cell(row=r, column=c).fill = FILL_EXCEPTION

    log_ws = wb.create_sheet("Run Log")
    write_run_log(log_ws, period, inputs, config_repr)

    # Summary last so it can reference the others' row counts
    write_summary_sheet(summary_ws, period, recon_df, anomaly_df)

    # Reorder: Summary first
    wb._sheets = [summary_ws, recon_ws, exc_ws, anom_ws, log_ws]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path

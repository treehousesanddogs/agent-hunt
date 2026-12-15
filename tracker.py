import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.formatting.rule import ColorScaleRule
from db import connect

COLS = ["title", "company", "location", "source", "posted", "age_days", "score",
        "status", "reason", "apply_result", "resume_path", "url"]
WIDTHS = [38, 22, 18, 10, 12, 9, 8, 16, 60, 30, 30, 50]

def _write(df, path):
    matches = df[df["status"] != "skipped"][COLS]
    skipped = df[df["status"] == "skipped"][COLS]
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        matches.to_excel(xw, sheet_name="Matches", index=False)
        skipped.to_excel(xw, sheet_name="Skipped", index=False)
    wb = load_workbook(path)
    for ws in wb.worksheets:
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="305496")
        for i, w in enumerate(WIDTHS):
            ws.column_dimensions[chr(65 + i)].width = w
        if ws.max_row > 1:
            ws.conditional_formatting.add(
                f"G2:G{ws.max_row}",
                ColorScaleRule(start_type="num", start_value=50, start_color="F8696B",
                               mid_type="num", mid_value=70, mid_color="FFEB84",
                               end_type="num", end_value=100, end_color="63BE7B"))
            for row in ws.iter_rows(min_row=2, min_col=12, max_col=12):
                for c in row:
                    if c.value:
                        c.hyperlink = c.value
                        c.font = Font(color="0563C1", underline="single")
    wb.save(path)

def export_tracker(path="tracker.xlsx"):
    db = connect()
    df = pd.read_sql("SELECT * FROM jobs", db)
    db.close()
    if df.empty:
        return
    posted = df["posted_at"].where(df["posted_at"].fillna("") != "", df["found_at"].str[:10])
    df["posted"] = pd.to_datetime(posted, errors="coerce")
    df["age_days"] = (pd.Timestamp.today().normalize() - df["posted"]).dt.days
    df = df.sort_values(["posted", "score"], ascending=[False, False])
    df["posted"] = df["posted"].dt.strftime("%Y-%m-%d")
    try:
        _write(df, path)
    except PermissionError:                  # Excel has the file open
        _write(df, "tracker_new.xlsx")
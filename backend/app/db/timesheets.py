"""Install the confirmation workflow on an initialized attendance database."""
import re
from pathlib import Path

from app.db.connection import is_postgres_connection


def install_timesheets(conn):
    pg = is_postgres_connection(conn)
    for statement in Path(__file__).with_suffix(".sql").read_text(encoding="utf-8").split(";"):
        if statement.strip():
            conn.execute(statement)
    if pg:
        # Only the backend connection should access these private HR tables.
        for table in ("sheet_periods", "employee_sheets", "sheet_versions", "sheet_events", "punch_changes",
                      "punch_effective", "daily_attendance_flags", "attendance_scan_days", "ot_windows"):
            conn.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        definition = conn.execute("SELECT pg_get_viewdef('public.v_attendance_daily'::regclass, true)").fetchone()[0]
    else:
        definition = conn.execute("SELECT sql FROM sqlite_master WHERE name='v_attendance_daily'").fetchone()[0]
    # Keep the operational label current even when a leave is approved after the scan.
    create_view = ("CREATE OR REPLACE VIEW v_unexcused_absences WITH (security_invoker=true)"
                   if pg else "CREATE VIEW IF NOT EXISTS v_unexcused_absences")
    conn.execute(create_view + """ AS
        SELECT f.employee_id,f.work_date FROM daily_attendance_flags f
        JOIN v_attendance_daily v ON v.employee_id=f.employee_id AND v.work_date=f.work_date
        WHERE f.code='unexcused_absence' AND v.check_in IS NULL AND v.check_out IS NULL
          AND v.is_weekend=0 AND v.is_holiday=0 AND v.status NOT IN ('on_leave','holiday','weekend')
          AND NOT EXISTS(SELECT 1 FROM leave_requests l WHERE l.employee_id=f.employee_id
            AND l.status='approved' AND f.work_date BETWEEN l.from_date AND l.to_date)
    """)
    if "punch_effective" in definition:
        return
    # Substitute effective punches before the existing leave, lunch and lateness calculations.
    source = """(SELECT raw.id, raw.employee_id, raw.work_date,
        COALESCE(c.new_in,raw.check_in) AS check_in, COALESCE(c.new_out,raw.check_out) AS check_out,
        CASE WHEN c.change_id IS NULL THEN raw.status ELSE 'present' END AS status,
        CASE WHEN c.change_id IS NULL THEN raw.source ELSE 'hr_adjusted' END AS source
        FROM attendance raw LEFT JOIN punch_effective p ON p.employee_id=raw.employee_id AND p.work_date=raw.work_date
        LEFT JOIN punch_changes c ON c.change_id=p.change_id) a"""
    definition, count = re.subn(r"\b(?:public\.)?attendance\s+(?:AS\s+)?a\b", source, definition, count=1, flags=re.I)
    if count != 1:
        raise ValueError("Không nhận diện được nguồn dữ liệu của v_attendance_daily")
    if pg:
        conn.execute("CREATE OR REPLACE VIEW public.v_attendance_daily WITH (security_invoker=true) AS " + definition)
    else:
        conn.execute("DROP VIEW v_attendance_daily")
        conn.execute(definition)

CREATE TABLE IF NOT EXISTS sheet_periods (
 period TEXT PRIMARY KEY, deadline TEXT, closed_at TEXT, closed_by TEXT, frozen TEXT
);
CREATE TABLE IF NOT EXISTS employee_sheets (
 period TEXT NOT NULL REFERENCES sheet_periods(period), employee_id TEXT NOT NULL REFERENCES employees(employee_id),
 revision INTEGER NOT NULL, state TEXT NOT NULL, snapshot TEXT NOT NULL, confirmed_at TEXT,
 PRIMARY KEY(period,employee_id)
);
CREATE TABLE IF NOT EXISTS sheet_versions (
 period TEXT NOT NULL, employee_id TEXT NOT NULL REFERENCES employees(employee_id), revision INTEGER NOT NULL,
 snapshot TEXT NOT NULL, issued_at TEXT NOT NULL, PRIMARY KEY(period,employee_id,revision)
);
CREATE TABLE IF NOT EXISTS sheet_events (
 event_id TEXT PRIMARY KEY, period TEXT NOT NULL, employee_id TEXT NOT NULL REFERENCES employees(employee_id),
 revision INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, note TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS punch_changes (
 change_id TEXT PRIMARY KEY, employee_id TEXT NOT NULL REFERENCES employees(employee_id), work_date DATE NOT NULL,
 original_in TIMESTAMP, original_out TIMESTAMP, new_in TIMESTAMP NOT NULL, new_out TIMESTAMP NOT NULL,
 reason TEXT NOT NULL, actor TEXT NOT NULL, approved_by TEXT, state TEXT NOT NULL,
 created TEXT NOT NULL, base_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS punch_changes_day ON punch_changes(employee_id,work_date,state);
CREATE TABLE IF NOT EXISTS punch_effective (
 employee_id TEXT NOT NULL, work_date DATE NOT NULL, change_id TEXT NOT NULL REFERENCES punch_changes(change_id),
 PRIMARY KEY(employee_id,work_date)
);
CREATE TABLE IF NOT EXISTS daily_attendance_flags (
 employee_id TEXT NOT NULL REFERENCES employees(employee_id), work_date DATE NOT NULL,
 code TEXT NOT NULL, detail TEXT NOT NULL, reviewed_by TEXT, review_note TEXT,
 PRIMARY KEY(employee_id,work_date,code)
);
CREATE TABLE IF NOT EXISTS attendance_scan_days (work_date DATE PRIMARY KEY);
CREATE TABLE IF NOT EXISTS ot_windows (
 employee_id TEXT NOT NULL, work_date DATE NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
 recorded_by TEXT NOT NULL, PRIMARY KEY(employee_id,work_date)
);

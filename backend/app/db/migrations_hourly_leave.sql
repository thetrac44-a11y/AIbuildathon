-- =============================================================================
-- ADDITIVE MIGRATION: HOURLY LEAVE REQUESTS – HR ATTENDANCE COPILOT
-- Target: Supabase PostgreSQL (idempotent, atomic, ZERO existing data modified)
--
-- Pre-migration checks verified on live Supabase:
--   1. Zero downstream views or functions depend on public.v_leave_requests or public.v_attendance_daily.
--   2. public.set_updated_at() trigger function already exists.
--   3. All existing rows in public.leave_requests automatically retain leave_unit = 'full_day'.
--
-- SAFE ROLLBACK PLAN (only if rolling back before hourly leave records are used in production):
--   BEGIN;
--     DROP TRIGGER IF EXISTS trg_leave_requests_updated_at ON public.leave_requests;
--     DROP VIEW IF EXISTS public.v_leave_requests;
--     -- Recreate original v_leave_requests with ((lr.to_date - lr.from_date) + 1) AS leave_days
--     -- and restore original v_attendance_daily definition from schema_postgres.sql.
--     ALTER TABLE public.leave_requests
--       DROP CONSTRAINT IF EXISTS leave_requests_hourly_fields_check,
--       DROP CONSTRAINT IF EXISTS leave_requests_leave_unit_check,
--       DROP COLUMN IF EXISTS leave_unit,
--       DROP COLUMN IF EXISTS start_time,
--       DROP COLUMN IF EXISTS end_time,
--       DROP COLUMN IF EXISTS leave_hours,
--       DROP COLUMN IF EXISTS updated_at;
--   COMMIT;
-- =============================================================================

BEGIN;

-- 1. Additive columns on public.leave_requests (zero duplicate table, existing rows stay 'full_day')
ALTER TABLE public.leave_requests
    ADD COLUMN IF NOT EXISTS leave_unit TEXT NOT NULL DEFAULT 'full_day',
    ADD COLUMN IF NOT EXISTS start_time TEXT NULL,
    ADD COLUMN IF NOT EXISTS end_time TEXT NULL,
    ADD COLUMN IF NOT EXISTS leave_hours NUMERIC(5, 2) NULL,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- 2. Strict data integrity constraints for full_day vs hourly leave
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'leave_requests_leave_unit_check'
    ) THEN
        ALTER TABLE public.leave_requests
            ADD CONSTRAINT leave_requests_leave_unit_check
            CHECK (leave_unit IN ('full_day', 'hourly'));
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'leave_requests_hourly_fields_check'
    ) THEN
        ALTER TABLE public.leave_requests
            ADD CONSTRAINT leave_requests_hourly_fields_check
            CHECK (
                (leave_unit = 'full_day' AND start_time IS NULL AND end_time IS NULL AND leave_hours IS NULL)
                OR
                (
                    leave_unit = 'hourly'
                    AND from_date = to_date
                    AND start_time IS NOT NULL
                    AND end_time IS NOT NULL
                    AND start_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                    AND end_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                    AND end_time > start_time
                    AND leave_hours IS NOT NULL
                    AND leave_hours > 0
                    AND leave_hours <= 8.0
                )
            );
    END IF;
END $$;

-- 3. Attach existing public.set_updated_at() trigger
DROP TRIGGER IF EXISTS trg_leave_requests_updated_at ON public.leave_requests;
CREATE TRIGGER trg_leave_requests_updated_at
    BEFORE UPDATE ON public.leave_requests
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- 4. Index for fast same-day hourly leave cross-checks with attendance & R1-R8
CREATE INDEX IF NOT EXISTS idx_leave_requests_emp_unit_status_dates
    ON public.leave_requests (employee_id, leave_unit, status, from_date, to_date);

-- 5. Recreate public.v_leave_requests atomically (upgrades leave_days to NUMERIC(8,4), preserves security_invoker & grants)
DROP VIEW IF EXISTS public.v_leave_requests;
CREATE VIEW public.v_leave_requests
WITH (security_invoker = true) AS
SELECT
    lr.request_id,
    lr.employee_id,
    e.full_name,
    e.department_id,
    d.name AS department_name,
    lr.leave_type,
    lr.from_date,
    lr.to_date,
    TO_CHAR(lr.from_date, 'YYYY-MM') AS period,
    CASE
        WHEN lr.leave_unit = 'hourly' AND lr.leave_hours IS NOT NULL
            THEN ROUND(lr.leave_hours / 8.0, 4)
        ELSE ((lr.to_date - lr.from_date) + 1)::NUMERIC(8, 4)
    END AS leave_days,
    lr.reason,
    lr.status,
    lr.reviewed_by,
    reviewer.full_name AS reviewer_name,
    lr.reviewed_at,
    lr.decision_note,
    lr.created_at,
    lr.requires_executive_approval,
    lr.leave_unit,
    lr.start_time,
    lr.end_time,
    lr.leave_hours,
    lr.updated_at
FROM public.leave_requests lr
JOIN public.employees e ON e.employee_id = lr.employee_id
JOIN public.departments d ON d.department_id = e.department_id
LEFT JOIN public.employees reviewer ON reviewer.employee_id = lr.reviewed_by;

REVOKE ALL ON public.v_leave_requests FROM anon, authenticated;
GRANT SELECT ON public.v_leave_requests TO service_role;

-- 6. Refresh public.v_attendance_daily via CREATE OR REPLACE VIEW (keeps exact 16 columns & types):
--    - Adjusts effective shift start when approved hourly leave starts at/before shift start (prevents false R1 late)
--    - Excludes overlapping approved hourly leave (net of 12:00-13:00 lunch) from work_hours (approved leave != worked time)
--    - NEVER modifies original attendance.check_in / check_out / status!
CREATE OR REPLACE VIEW public.v_attendance_daily
WITH (security_invoker = true) AS
SELECT
    a.id,
    a.employee_id,
    e.full_name,
    e.department_id,
    d.name AS department_name,
    a.work_date,
    TO_CHAR(a.work_date, 'YYYY-MM') AS period,
    a.check_in,
    a.check_out,
    a.status,
    a.source,
    CASE
        WHEN a.status = 'present'
         AND a.check_in IS NOT NULL
         AND (EXTRACT(EPOCH FROM (a.check_in - (a.work_date::timestamp + GREATEST(
                 COALESCE(pol.work_start, TIME '08:30'),
                 COALESCE(hl_start.effective_start, COALESCE(pol.work_start, TIME '08:30'))
             ))))::numeric / 60.0)
             > COALESCE(pol.grace_late_minutes, 5)
        THEN ROUND(
            EXTRACT(EPOCH FROM (a.check_in - (a.work_date::timestamp + GREATEST(
                COALESCE(pol.work_start, TIME '08:30'),
                COALESCE(hl_start.effective_start, COALESCE(pol.work_start, TIME '08:30'))
            ))))::numeric / 60.0
        )::INTEGER
        ELSE 0
    END AS late_minutes,
    CASE
        WHEN a.status = 'present'
         AND a.check_in IS NOT NULL
         AND (EXTRACT(EPOCH FROM (a.check_in - (a.work_date::timestamp + GREATEST(
                 COALESCE(pol.work_start, TIME '08:30'),
                 COALESCE(hl_start.effective_start, COALESCE(pol.work_start, TIME '08:30'))
             ))))::numeric / 60.0)
             > COALESCE(pol.grace_late_minutes, 5)
        THEN 1 ELSE 0
    END AS is_late,
    CASE
        WHEN a.status = 'present' AND a.check_in IS NOT NULL AND a.check_out IS NOT NULL
        THEN ROUND(GREATEST(
            0.0::numeric,
            (EXTRACT(EPOCH FROM (a.check_out - a.check_in))::numeric / 3600.0)
            - CASE
                WHEN (EXTRACT(EPOCH FROM (a.check_out - a.check_in))::numeric / 3600.0) > 5.0
                THEN (COALESCE(pol.break_minutes, 60)::numeric / 60.0)
                ELSE 0.0::numeric
              END
            - COALESCE(hl_overlap.overlap_leave_hours, 0.0::numeric)
        ), 2)
        ELSE 0.0::numeric
    END AS work_hours,
    CASE WHEN EXTRACT(ISODOW FROM a.work_date) IN (6, 7) THEN 1 ELSE 0 END AS is_weekend,
    CASE WHEN h.holiday_date IS NOT NULL THEN 1 ELSE 0 END AS is_holiday
FROM public.attendance a
JOIN public.employees e ON e.employee_id = a.employee_id
JOIN public.departments d ON d.department_id = e.department_id
LEFT JOIN public.holidays h ON h.holiday_date = a.work_date
LEFT JOIN LATERAL (
    SELECT
        ap.work_start,
        ap.grace_late_minutes,
        ap.break_minutes
    FROM public.attendance_policies ap
    WHERE ap.is_active = TRUE
      AND (ap.department_id = e.department_id OR ap.department_id IS NULL)
      AND ap.effective_from <= a.work_date
      AND (ap.effective_to IS NULL OR ap.effective_to >= a.work_date)
    ORDER BY (ap.department_id IS NOT NULL) DESC, ap.effective_from DESC, ap.policy_id DESC
    LIMIT 1
) pol ON TRUE
LEFT JOIN LATERAL (
    SELECT CASE
        WHEN MAX(lr.end_time::time) >= TIME '12:00' AND MAX(lr.end_time::time) < TIME '13:00'
            THEN TIME '13:00'
        ELSE MAX(lr.end_time::time)
    END AS effective_start
    FROM public.leave_requests lr
    WHERE lr.employee_id = a.employee_id
      AND lr.status = 'approved'
      AND lr.leave_unit = 'hourly'
      AND lr.from_date = a.work_date
      AND lr.start_time IS NOT NULL
      AND lr.end_time IS NOT NULL
      AND lr.start_time::time <= COALESCE(pol.work_start, TIME '08:30')
) hl_start ON TRUE
LEFT JOIN LATERAL (
    SELECT COALESCE(SUM(
        GREATEST(
            0.0::numeric,
            (
                EXTRACT(EPOCH FROM (
                    LEAST(a.check_out, a.work_date::timestamp + lr.end_time::time)
                    - GREATEST(a.check_in, a.work_date::timestamp + lr.start_time::time)
                ))::numeric
                - CASE
                    WHEN (EXTRACT(EPOCH FROM (a.check_out - a.check_in))::numeric / 3600.0) > 5.0
                    THEN GREATEST(
                        0.0::numeric,
                        EXTRACT(EPOCH FROM (
                            LEAST(
                                LEAST(a.check_out, a.work_date::timestamp + lr.end_time::time),
                                a.work_date::timestamp + TIME '13:00'
                            )
                            - GREATEST(
                                GREATEST(a.check_in, a.work_date::timestamp + lr.start_time::time),
                                a.work_date::timestamp + TIME '12:00'
                            )
                        ))::numeric
                    )
                    ELSE 0.0::numeric
                  END
            ) / 3600.0
        )
    ), 0.0::numeric) AS overlap_leave_hours
    FROM public.leave_requests lr
    WHERE lr.employee_id = a.employee_id
      AND lr.status = 'approved'
      AND lr.leave_unit = 'hourly'
      AND lr.from_date = a.work_date
      AND lr.start_time IS NOT NULL
      AND lr.end_time IS NOT NULL
      AND a.check_in IS NOT NULL
      AND a.check_out IS NOT NULL
) hl_overlap ON TRUE;

REVOKE ALL ON public.v_attendance_daily FROM anon, authenticated;
GRANT SELECT ON public.v_attendance_daily TO service_role;

COMMIT;

-- R3: low_hours (PostgreSQL)
-- Approved hourly leave hours are cross-checked without adding them to worked hours.
SELECT
    a.employee_id,
    a.full_name,
    a.department_id,
    a.department_name,
    a.period,
    COUNT(*) AS low_hour_days,
    ROUND(AVG(a.work_hours)::numeric, 2) AS avg_work_hours,
    STRING_AGG(a.work_date::TEXT || ' (' || a.work_hours::TEXT || 'h)', '; ' ORDER BY a.work_date) AS sample_dates,
    CASE
        WHEN COUNT(*) >= 12 THEN 'high'
        WHEN COUNT(*) >= 8 THEN 'medium'
        ELSE 'low'
    END AS severity
FROM v_attendance_daily a
LEFT JOIN (
    SELECT
        employee_id,
        from_date,
        SUM(leave_hours) AS approved_hourly_hours
    FROM public.leave_requests
    WHERE status = 'approved'
      AND leave_unit = 'hourly'
      AND leave_hours IS NOT NULL
    GROUP BY employee_id, from_date
) hl
  ON hl.employee_id = a.employee_id
 AND hl.from_date = a.work_date
WHERE a.status = 'present'
  AND a.check_in IS NOT NULL
  AND a.check_out IS NOT NULL
  AND (a.work_hours + COALESCE(hl.approved_hourly_hours, 0.0)) < 7.0
  AND (CAST(:period AS TEXT) IS NULL OR a.period = :period)
GROUP BY a.employee_id, a.full_name, a.department_id, a.department_name, a.period
HAVING COUNT(*) >= 5
ORDER BY a.period DESC, low_hour_days DESC, a.employee_id ASC;

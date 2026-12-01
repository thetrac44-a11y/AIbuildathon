-- R3: low_hours
-- Trigger: >= 5 days in a month with (work_hours + approved_hourly_leave_hours) < 7.0 (excluding missing punches)
-- Note: Approved hourly leave hours are NOT counted as worked hours, but cross-checked here so approved hourly leave does not cause false low-hour warnings.
-- Severity: low (5-7), medium (8-11), high (12+)
SELECT
    a.employee_id,
    a.full_name,
    a.department_id,
    a.department_name,
    a.period,
    COUNT(*) AS low_hour_days,
    ROUND(AVG(a.work_hours), 2) AS avg_work_hours,
    GROUP_CONCAT(a.work_date || ' (' || a.work_hours || 'h)', '; ') AS sample_dates,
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
    FROM leave_requests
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
  AND (:period IS NULL OR a.period = :period)
GROUP BY a.employee_id, a.full_name, a.department_id, a.department_name, a.period
HAVING COUNT(*) >= 5
ORDER BY a.period DESC, low_hour_days DESC, a.employee_id ASC;

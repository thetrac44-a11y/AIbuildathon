export interface ShiftPolicyConfig {
  work_start: string;
  work_end: string;
  lunch_start?: string | null;
  lunch_end?: string | null;
  break_minutes?: number;
  target_work_hours: number;
}

export const DEFAULT_SHIFT_POLICY: ShiftPolicyConfig = {
  work_start: '08:30',
  work_end: '17:30',
  lunch_start: '12:00',
  lunch_end: '13:00',
  break_minutes: 60,
  target_work_hours: 8,
};

export interface HourlyLeavePreview {
  valid: boolean;
  error?: string;
  hours: number;
  days: number;
  lunchDeductedMinutes: number;
}

const HHMM_REGEX = /^([01]\d|2[0-3]):([0-5]\d)$/;

export function parseHhmmMinutes(value: string): number | null {
  const cleaned = (value || '').trim();
  const match = HHMM_REGEX.exec(cleaned);
  if (!match) return null;
  return Number(match[1]) * 60 + Number(match[2]);
}

export function formatLeaveNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return '0';
  }
  const rounded = Math.round(Number(value) * 10000) / 10000;
  return Number.isInteger(rounded) ? String(rounded) : String(rounded);
}

export function getTodayDateInVietnam(now: Date = new Date()): string {
  try {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Ho_Chi_Minh',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(now);
    const y = parts.find((p) => p.type === 'year')?.value;
    const m = parts.find((p) => p.type === 'month')?.value;
    const d = parts.find((p) => p.type === 'day')?.value;
    if (y && m && d) return `${y}-${m}-${d}`;
  } catch {
    // Fallback below
  }
  return now.toISOString().slice(0, 10);
}

export function computeHourlyLeavePreview(
  startTime: string,
  endTime: string,
  policy: ShiftPolicyConfig = DEFAULT_SHIFT_POLICY
): HourlyLeavePreview {
  const startMin = parseHhmmMinutes(startTime);
  const endMin = parseHhmmMinutes(endTime);
  if (startMin === null || endMin === null) {
    return {
      valid: false,
      error: 'Vui lòng chọn đầy đủ giờ bắt đầu và giờ kết thúc hợp lệ (HH:MM).',
      hours: 0,
      days: 0,
      lunchDeductedMinutes: 0,
    };
  }

  const workStart = policy.work_start || DEFAULT_SHIFT_POLICY.work_start;
  const workEnd = policy.work_end || DEFAULT_SHIFT_POLICY.work_end;
  const shiftStartMin = parseHhmmMinutes(workStart) ?? 8 * 60 + 30;
  const shiftEndMin = parseHhmmMinutes(workEnd) ?? 17 * 60 + 30;
  const targetHours = policy.target_work_hours > 0 ? policy.target_work_hours : 8;

  if (endMin <= startMin) {
    return {
      valid: false,
      error: 'Giờ kết thúc phải lớn hơn giờ bắt đầu.',
      hours: 0,
      days: 0,
      lunchDeductedMinutes: 0,
    };
  }

  if (startMin < shiftStartMin || endMin > shiftEndMin) {
    return {
      valid: false,
      error: `Khoảng thời gian nghỉ theo giờ phải nằm trong ca làm việc (${workStart} – ${workEnd}).`,
      hours: 0,
      days: 0,
      lunchDeductedMinutes: 0,
    };
  }

  let lunchDeductedMinutes = 0;
  if (policy.lunch_start && policy.lunch_end) {
    const lunchStartMin = parseHhmmMinutes(policy.lunch_start);
    const lunchEndMin = parseHhmmMinutes(policy.lunch_end);
    if (lunchStartMin !== null && lunchEndMin !== null && lunchEndMin > lunchStartMin) {
      lunchDeductedMinutes = Math.max(0, Math.min(endMin, lunchEndMin) - Math.max(startMin, lunchStartMin));
    }
  }

  const netMinutes = endMin - startMin - lunchDeductedMinutes;
  if (netMinutes <= 0) {
    return {
      valid: false,
      error: `Khoảng thời gian chọn nằm hoàn toàn trong giờ nghỉ trưa (${policy.lunch_start} – ${policy.lunch_end}).`,
      hours: 0,
      days: 0,
      lunchDeductedMinutes,
    };
  }

  if (netMinutes < 30) {
    return {
      valid: false,
      error: 'Thời gian nghỉ theo giờ tối thiểu là 30 phút (0.5 giờ).',
      hours: 0,
      days: 0,
      lunchDeductedMinutes,
    };
  }

  if (netMinutes % 30 !== 0) {
    return {
      valid: false,
      error: 'Thời gian nghỉ theo giờ phải theo bước 30 phút (ví dụ: 0.5 giờ, 1 giờ, 1.5 giờ, 2 giờ).',
      hours: 0,
      days: 0,
      lunchDeductedMinutes,
    };
  }

  const hours = Math.round((netMinutes / 60) * 100) / 100;
  if (hours > targetHours + 1e-6) {
    return {
      valid: false,
      error: `Tổng số giờ nghỉ theo giờ trong ngày không được vượt quá ${targetHours} giờ.`,
      hours: 0,
      days: 0,
      lunchDeductedMinutes,
    };
  }

  const days = Math.round((hours / targetHours) * 10000) / 10000;
  return {
    valid: true,
    hours,
    days,
    lunchDeductedMinutes,
  };
}

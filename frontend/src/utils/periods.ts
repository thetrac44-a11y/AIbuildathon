export const VIETNAM_TIMEZONE = 'Asia/Ho_Chi_Minh';
export const HISTORICAL_START_PERIOD = '2026-06';

const PERIOD_RE = /^(\d{4})-(0[1-9]|1[0-2])$/;

export interface PeriodOption {
  value: string;
  label: string;
}

export interface BuildAvailablePeriodsOptions {
  now?: Date;
  startPeriod?: string;
  minMonths?: number;
  maxMonths?: number;
  includePeriod?: string | null;
}

export function isValidPeriod(period: string | null | undefined): period is string {
  return typeof period === 'string' && PERIOD_RE.test(period.trim());
}

function parsePeriodParts(period: string): { year: number; month: number } | null {
  const match = PERIOD_RE.exec(period.trim());
  if (!match) return null;
  return {
    year: Number(match[1]),
    month: Number(match[2]),
  };
}

function toPeriodIndex(year: number, month: number): number {
  return year * 12 + (month - 1);
}

function fromPeriodIndex(idx: number): string {
  const year = Math.floor(idx / 12);
  const month = (idx % 12) + 1;
  return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}`;
}

/**
 * Resolve current YYYY-MM strictly in Asia/Ho_Chi_Minh (+07:00) timezone.
 * Never uses UTC `.toISOString()` or host-dependent `getMonth()`.
 */
export function getCurrentPeriodInVietnam(now: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: VIETNAM_TIMEZONE,
    year: 'numeric',
    month: '2-digit',
  }).formatToParts(now);

  const year = parts.find((p) => p.type === 'year')?.value;
  const month = parts.find((p) => p.type === 'month')?.value;
  if (year && month && PERIOD_RE.test(`${year}-${month}`)) {
    return `${year}-${month}`;
  }

  // Defensive UTC+7 fallback in case Intl parts are unavailable in minimal runtimes
  const vnDate = new Date(now.getTime() + 7 * 60 * 60 * 1000);
  const y = vnDate.getUTCFullYear();
  const m = String(vnDate.getUTCMonth() + 1).padStart(2, '0');
  return `${y}-${m}`;
}

/**
 * Format YYYY-MM to Vietnamese label "Tháng MM/YYYY" without Date timezone parsing.
 */
export function formatPeriodLabel(period: string): string {
  const parsed = parsePeriodParts(period);
  if (!parsed) return period;
  return `Tháng ${String(parsed.month).padStart(2, '0')}/${parsed.year}`;
}

/**
 * Generate descending month options independent of latest DB attendance records.
 * Always includes the current Asia/Ho_Chi_Minh month first plus historical months.
 */
export function buildAvailablePeriods(options: BuildAvailablePeriodsOptions = {}): PeriodOption[] {
  const {
    now = new Date(),
    startPeriod = HISTORICAL_START_PERIOD,
    minMonths = 6,
    maxMonths = 24,
    includePeriod = null,
  } = options;

  const currentPeriod = getCurrentPeriodInVietnam(now);
  const curParts = parsePeriodParts(currentPeriod)!;
  const curIdx = toPeriodIndex(curParts.year, curParts.month);

  const startParts = parsePeriodParts(startPeriod);
  const minWindowEndIdx = curIdx - Math.max(1, minMonths) + 1;
  const historicalEndIdx = startParts
    ? Math.min(toPeriodIndex(startParts.year, startParts.month), minWindowEndIdx)
    : minWindowEndIdx;
  const clampedEndIdx = Math.max(historicalEndIdx, curIdx - Math.max(1, maxMonths) + 1);

  const idxSet = new Set<number>();
  for (let idx = curIdx; idx >= clampedEndIdx; idx -= 1) {
    idxSet.add(idx);
  }

  if (isValidPeriod(includePeriod)) {
    const incParts = parsePeriodParts(includePeriod)!;
    idxSet.add(toPeriodIndex(incParts.year, incParts.month));
  }

  return Array.from(idxSet)
    .sort((a, b) => b - a)
    .map((idx) => {
      const value = fromPeriodIndex(idx);
      return { value, label: formatPeriodLabel(value) };
    });
}

import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider, AuthUser } from '../context/AuthContext';
import { DEFAULT_ROLE_PERMISSIONS } from '../config/navigation';
import { AppRoutes } from '../App';
import {
  buildAvailablePeriods,
  formatPeriodLabel,
  getCurrentPeriodInVietnam,
} from '../utils/periods';

function makeHrUser(): AuthUser {
  return {
    user_id: 'USR002',
    username: 'hr@company.vn',
    employee_id: 'NV002',
    full_name: 'Trần Thị HR',
    role: 'hr',
    department_id: 'DEPT_HR',
    department_name: 'Nhân sự',
    position: 'Chuyên viên Nhân sự',
    manager_id: null,
    manager_name: null,
    start_date: '2024-01-01',
    annual_leave_balance: 12,
    used_annual_leave: 2,
    remaining_annual_leave: 10,
    employment_status: 'active',
    must_change_password: false,
    permissions: DEFAULT_ROLE_PERMISSIONS.hr,
    allowed_screens: [],
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Period utilities – Asia/Ho_Chi_Minh timezone & calendar generation', () => {
  it('resolves exact YYYY-MM in Asia/Ho_Chi_Minh across UTC midnight boundary', () => {
    // 2026-11-30 23:59:59+07:00 == 2026-11-30T16:59:59Z -> still November in VN
    expect(getCurrentPeriodInVietnam(new Date('2026-11-30T16:59:59Z'))).toBe('2026-11');
    // 2026-12-01 00:00:01+07:00 == 2026-11-30T17:00:01Z -> already December in VN (despite Nov 30 UTC!)
    expect(getCurrentPeriodInVietnam(new Date('2026-11-30T17:00:01Z'))).toBe('2026-12');
    // Year rollover: 2027-01-01 00:15:00+07:00 == 2026-12-31T17:15:00Z -> 2027-01
    expect(getCurrentPeriodInVietnam(new Date('2026-12-31T17:15:00Z'))).toBe('2027-01');
  });

  it('builds descending month list independently of DB records and preserves historical months', () => {
    const novOptions = buildAvailablePeriods({ now: new Date('2026-11-30T10:00:00+07:00') });
    expect(novOptions.map((o) => o.value)).toEqual([
      '2026-11',
      '2026-10',
      '2026-09',
      '2026-08',
      '2026-07',
      '2026-06',
    ]);

    const decOptions = buildAvailablePeriods({ now: new Date('2026-12-01T08:00:00+07:00') });
    expect(decOptions[0]).toEqual({ value: '2026-12', label: 'Tháng 12/2026' });
    expect(decOptions.map((o) => o.value)).toEqual([
      '2026-12',
      '2026-11',
      '2026-10',
      '2026-09',
      '2026-08',
      '2026-07',
      '2026-06',
    ]);
    expect(formatPeriodLabel('2026-12')).toBe('Tháng 12/2026');
  });
});

describe('AttendancePage – Current Month Filter Bugfix (Mandatory Scenarios)', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('1. On 30/11/2026 (Asia/Ho_Chi_Minh): defaults to month 11/2026 and fetches period=2026-11', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-11-30T15:00:00+07:00'));

    const calledUrls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        calledUrls.push(url);
        if (url.includes('/api/notifications/unread-count')) return jsonResponse({ unread_count: 0 });
        if (url.includes('/api/attendance?')) {
          return jsonResponse({
            total: 1,
            page: 1,
            page_size: 25,
            total_pages: 1,
            items: [
              {
                id: 1101,
                employee_id: 'NV007',
                full_name: 'Nguyễn Văn An',
                department_id: 'DEPT_SALES',
                department_name: 'Kinh doanh',
                work_date: '2026-11-30',
                check_in: '2026-11-30 08:20:00',
                check_out: '2026-11-30 17:30:00',
                work_hours: 8.0,
                late_minutes: 0,
                is_late: 0,
                status: 'present',
                source: 'face_kiosk',
                evidence_status: 'none',
                evidence_count: 0,
                anomaly_count: 0,
              },
            ],
          });
        }
        return jsonResponse({});
      })
    );

    render(
      <AuthProvider initialTestUser={makeHrUser()}>
        <MemoryRouter initialEntries={['/attendance']}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    const periodSelect = (await screen.findByLabelText('Chọn kỳ tháng')) as HTMLSelectElement;
    expect(periodSelect.value).toBe('2026-11');
    expect(Array.from(periodSelect.options).map((o) => o.value)).toContain('2026-11');
    expect(Array.from(periodSelect.options).map((o) => o.value)).not.toContain('2026-12');

    await waitFor(() => {
      expect(calledUrls.some((u) => u.includes('/api/attendance?') && u.includes('period=2026-11'))).toBe(true);
      expect(screen.getByText('2026-11-30')).toBeTruthy();
    });
  });

  it('2 & 3. On 01/12/2026 (even at 00:10+07 / Nov 30 UTC): defaults to 12/2026 and shows empty state when Dec has no data (never leaks Nov data)', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    // 2026-12-01 00:10:00+07:00 == 2026-11-30 17:10:00Z
    vi.setSystemTime(new Date('2026-11-30T17:10:00Z'));

    const calledUrls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        calledUrls.push(url);
        if (url.includes('/api/notifications/unread-count')) return jsonResponse({ unread_count: 0 });
        if (url.includes('/api/attendance?') && url.includes('period=2026-12')) {
          return jsonResponse({
            total: 0,
            page: 1,
            page_size: 25,
            total_pages: 1,
            items: [],
          });
        }
        if (url.includes('/api/attendance?') && url.includes('period=2026-11')) {
          return jsonResponse({
            total: 1,
            page: 1,
            page_size: 25,
            total_pages: 1,
            items: [
              {
                id: 1102,
                employee_id: 'NV008',
                full_name: 'Trần Thị Bích',
                department_id: 'DEPT_SALES',
                department_name: 'Kinh doanh',
                work_date: '2026-11-28',
                check_in: '2026-11-28 08:25:00',
                check_out: '2026-11-28 17:35:00',
                work_hours: 8.0,
                late_minutes: 0,
                is_late: 0,
                status: 'present',
                source: 'face_kiosk',
                evidence_status: 'none',
                evidence_count: 0,
                anomaly_count: 0,
              },
            ],
          });
        }
        return jsonResponse({});
      })
    );

    render(
      <AuthProvider initialTestUser={makeHrUser()}>
        <MemoryRouter initialEntries={['/attendance']}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    const periodSelect = (await screen.findByLabelText('Chọn kỳ tháng')) as HTMLSelectElement;
    expect(periodSelect.value).toBe('2026-12');
    expect(Array.from(periodSelect.options).map((o) => o.value)).toEqual([
      '2026-12',
      '2026-11',
      '2026-10',
      '2026-09',
      '2026-08',
      '2026-07',
      '2026-06',
    ]);

    // Empty state for December 2026, ZERO November records leaked
    await waitFor(() => {
      expect(calledUrls.some((u) => u.includes('/api/attendance?') && u.includes('period=2026-12'))).toBe(true);
      expect(screen.getByText('Chưa có dữ liệu chấm công trong Tháng 12/2026')).toBeTruthy();
    });
    expect(screen.queryByText('Trần Thị Bích')).toBeNull();
    expect(screen.queryByText('2026-11-28')).toBeNull();

    // 5. Switch to historical month 11/2026 -> November records load accurately
    fireEvent.change(periodSelect, { target: { value: '2026-11' } });
    await waitFor(() => {
      expect(calledUrls.some((u) => u.includes('/api/attendance?') && u.includes('period=2026-11'))).toBe(true);
      expect(screen.getByText('Trần Thị Bích')).toBeTruthy();
      expect(screen.getByText('2026-11-28')).toBeTruthy();
    });

    // Switch back to empty month 12/2026 -> November records vanish, December empty state returns
    fireEvent.change(periodSelect, { target: { value: '2026-12' } });
    await waitFor(() => {
      expect(screen.getByText('Chưa có dữ liệu chấm công trong Tháng 12/2026')).toBeTruthy();
    });
    expect(screen.queryByText('Trần Thị Bích')).toBeNull();
  });

  it('4. On 01/12/2026 when December HAS attendance records: renders exact December records', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-01T10:30:00+07:00'));

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/api/notifications/unread-count')) return jsonResponse({ unread_count: 0 });
        if (url.includes('/api/attendance?') && url.includes('period=2026-12')) {
          return jsonResponse({
            total: 1,
            page: 1,
            page_size: 25,
            total_pages: 1,
            items: [
              {
                id: 1201,
                employee_id: 'NV007',
                full_name: 'Nguyễn Văn An',
                department_id: 'DEPT_SALES',
                department_name: 'Kinh doanh',
                work_date: '2026-12-01',
                check_in: '2026-12-01 08:18:00',
                check_out: null,
                work_hours: 0,
                late_minutes: 0,
                is_late: 0,
                status: 'present',
                source: 'face_kiosk',
                evidence_status: 'none',
                evidence_count: 0,
                anomaly_count: 0,
              },
            ],
          });
        }
        return jsonResponse({});
      })
    );

    render(
      <AuthProvider initialTestUser={makeHrUser()}>
        <MemoryRouter initialEntries={['/attendance']}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    const periodSelect = (await screen.findByLabelText('Chọn kỳ tháng')) as HTMLSelectElement;
    expect(periodSelect.value).toBe('2026-12');

    await waitFor(() => {
      expect(screen.getByText('2026-12-01')).toBeTruthy();
      expect(screen.getByText('Nguyễn Văn An')).toBeTruthy();
      expect(screen.getByText('08:18:00')).toBeTruthy();
    });
    expect(screen.queryByText(/Chưa có dữ liệu chấm công/i)).toBeNull();
  });
});

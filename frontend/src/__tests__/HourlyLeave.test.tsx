import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider, AuthUser } from '../context/AuthContext';
import { AppRoutes } from '../App';
import { computeHourlyLeavePreview, DEFAULT_SHIFT_POLICY } from '../utils/hourlyLeave';

function makeUser(role: 'employee' | 'hr'): AuthUser {
  return {
    user_id: role === 'hr' ? 'USR002' : 'USR007',
    username: role === 'hr' ? 'hr@company.vn' : 'nv007@company.vn',
    employee_id: role === 'hr' ? 'NV002' : 'NV007',
    full_name: role === 'hr' ? 'Nguyễn Thị Mai' : 'Lê Hoàng Nam',
    role,
    department_id: role === 'hr' ? 'DEPT_HR' : 'DEPT_ENG',
    department_name: role === 'hr' ? 'Nhân sự' : 'Kỹ thuật',
    position: role === 'hr' ? 'Trưởng bộ phận Nhân sự' : 'Kỹ sư Phần mềm',
    manager_id: null,
    manager_name: 'Phạm Quốc Hùng',
    start_date: '2024-01-01',
    annual_leave_balance: 12,
    used_annual_leave: 0,
    remaining_annual_leave: 12,
    employment_status: 'active',
    must_change_password: false,
    allowed_screens:
      role === 'hr'
        ? ['dashboard', 'attendance', 'leaves', 'anomalies', 'assistant', 'reports', 'profile']
        : ['dashboard', 'attendance', 'leaves', 'anomalies', 'assistant', 'profile'],
  };
}

describe('Hourly Leave Calculation & LeavesPage UI', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('computes 2h, 30m, lunch auto-deduction, and rejects invalid hourly windows', () => {
    const p2h = computeHourlyLeavePreview('14:00', '16:00', DEFAULT_SHIFT_POLICY);
    expect(p2h.valid).toBe(true);
    expect(p2h.hours).toBe(2);
    expect(p2h.days).toBe(0.25);

    const p30m = computeHourlyLeavePreview('09:00', '09:30', DEFAULT_SHIFT_POLICY);
    expect(p30m.valid).toBe(true);
    expect(p30m.hours).toBe(0.5);
    expect(p30m.days).toBe(0.0625);

    const pLunch = computeHourlyLeavePreview('11:00', '14:00', DEFAULT_SHIFT_POLICY);
    expect(pLunch.valid).toBe(true);
    expect(pLunch.hours).toBe(2);
    expect(pLunch.days).toBe(0.25);
    expect(pLunch.lunchDeductedMinutes).toBe(60);

    expect(computeHourlyLeavePreview('15:00', '14:00', DEFAULT_SHIFT_POLICY).valid).toBe(false);
    expect(computeHourlyLeavePreview('07:30', '09:30', DEFAULT_SHIFT_POLICY).valid).toBe(false);
    expect(computeHourlyLeavePreview('16:00', '18:30', DEFAULT_SHIFT_POLICY).valid).toBe(false);
    expect(computeHourlyLeavePreview('12:00', '13:00', DEFAULT_SHIFT_POLICY).valid).toBe(false);
    expect(computeHourlyLeavePreview('09:00', '09:15', DEFAULT_SHIFT_POLICY).valid).toBe(false);
  });

  it('allows employee to switch to Nghỉ theo giờ, previews duration, validates errors, and submits payload', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (init?.method === 'POST' && String(url).includes('/leaves')) {
        return Promise.resolve({
          ok: true,
          status: 201,
          json: async () => ({
            status: 'ok',
            request: {
              request_id: 99,
              leave_unit: 'hourly',
              from_date: '2026-12-03',
              to_date: '2026-12-03',
              start_time: '14:00',
              end_time: '16:00',
              leave_hours: 2,
              leave_days: 0.25,
              status: 'pending',
            },
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({
          total: 0,
          period: '2026-12',
          kpis: { pending: 0, pending_all: 0, approved: 0, rejected: 0 },
          my_balance: { annual_leave_balance: 12, used_annual_leave: 0, remaining_annual_leave: 12 },
          shift_policy: DEFAULT_SHIFT_POLICY,
          items: [],
        }),
      });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <AuthProvider initialTestUser={makeUser('employee')}>
        <MemoryRouter initialEntries={['/leaves']}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    const createBtn = await screen.findByRole('button', { name: /Tạo đơn nghỉ phép/i });
    fireEvent.click(createBtn);

    // Default is Nghỉ nguyên ngày (shows Từ ngày / Đến ngày)
    expect(screen.getByText('Từ ngày')).toBeInTheDocument();
    expect(screen.getByText('Đến ngày')).toBeInTheDocument();

    // Switch to Nghỉ theo giờ
    fireEvent.click(screen.getByRole('button', { name: /Nghỉ theo giờ/i }));
    expect(screen.getByText('Ngày nghỉ')).toBeInTheDocument();
    expect(screen.getByText('2 giờ (0.25 ngày phép)')).toBeInTheDocument();

    // Enter invalid range (end <= start) -> shows validation alert and disables submit
    const startInput = screen.getByLabelText('Từ giờ');
    const endInput = screen.getByLabelText('Đến giờ');
    fireEvent.change(startInput, { target: { value: '15:00' } });
    fireEvent.change(endInput, { target: { value: '14:00' } });
    expect(screen.getByRole('alert')).toHaveTextContent('Giờ kết thúc phải lớn hơn giờ bắt đầu.');
    expect(screen.getByRole('button', { name: 'Gửi đơn' })).toBeDisabled();

    // Enter valid afternoon window 14:00 - 16:00 via preset & submit
    fireEvent.click(screen.getByRole('button', { name: '14:00–16:00' }));
    expect(screen.getByText('2 giờ (0.25 ngày phép)')).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText('Nhập lý do xin nghỉ...'), {
      target: { value: 'Đi khám răng buổi chiều' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi đơn' }));

    await waitFor(() => {
      const postCall = fetchMock.mock.calls.find(
        ([u, opts]) => String(u).includes('/leaves') && opts?.method === 'POST'
      );
      expect(postCall).toBeTruthy();
      const body = JSON.parse(String(postCall?.[1]?.body));
      expect(body.leave_unit).toBe('hourly');
      expect(body.start_time).toBe('14:00');
      expect(body.end_time).toBe('16:00');
      expect(body.from_date).toBe(body.to_date);
    });
  });

  it('displays hourly leave details cleanly in list and HR review modal', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (String(url).includes('/leaves/42')) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            request: { request_id: 42 },
            timeline: [
              {
                id: 1,
                action: 'submit',
                note: 'Đưa con đi tiêm chủng',
                created_at: '2026-12-01 09:10:00',
                actor_username: 'nv007@company.vn',
                actor_name: 'Lê Hoàng Nam',
              },
            ],
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({
          total: 2,
          period: '2026-12',
          kpis: { pending: 1, pending_all: 1, approved: 1, rejected: 0 },
          my_balance: { annual_leave_balance: 12, used_annual_leave: 0.25, remaining_annual_leave: 11.75 },
          shift_policy: DEFAULT_SHIFT_POLICY,
          items: [
            {
              request_id: 42,
              employee_id: 'NV007',
              full_name: 'Lê Hoàng Nam',
              department_name: 'Kỹ thuật',
              leave_type: 'annual',
              leave_unit: 'hourly',
              from_date: '2026-12-03',
              to_date: '2026-12-03',
              start_time: '14:00',
              end_time: '16:00',
              leave_hours: 2,
              leave_days: 0.25,
              reason: 'Đưa con đi tiêm chủng',
              status: 'pending',
              reviewed_by: null,
              decision_note: null,
              created_at: '2026-12-01 09:10:00',
              can_review: true,
              can_cancel: false,
            },
            {
              request_id: 41,
              employee_id: 'NV008',
              full_name: 'Trần Thu Hà',
              department_name: 'Kỹ thuật',
              leave_type: 'annual',
              leave_unit: 'full_day',
              from_date: '2026-12-05',
              to_date: '2026-12-06',
              start_time: null,
              end_time: null,
              leave_hours: null,
              leave_days: 2,
              reason: 'Về quê cuối tuần',
              status: 'approved',
              reviewed_by: 'NV002',
              decision_note: 'Đồng ý',
              created_at: '2026-12-01 08:00:00',
              can_review: false,
              can_cancel: false,
            },
          ],
        }),
      });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <AuthProvider initialTestUser={makeUser('hr')}>
        <MemoryRouter initialEntries={['/leaves']}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByText('11.75 ngày')).toBeInTheDocument();
    expect(screen.getByText('Theo giờ')).toBeInTheDocument();
    expect(screen.getByText('2026-12-03 · 14:00–16:00')).toBeInTheDocument();
    expect(screen.getByText('2 giờ')).toBeInTheDocument();
    expect(screen.getByText('(0.25 ngày phép)')).toBeInTheDocument();
    expect(screen.getByText('2026-12-05 → 2026-12-06')).toBeInTheDocument();

    // Open HR review modal
    fireEvent.click(screen.getByRole('button', { name: 'Xem & Duyệt' }));
    expect(await screen.findByText('Chi tiết đơn nghỉ phép #42')).toBeInTheDocument();
    expect(screen.getByText('Nghỉ theo giờ')).toBeInTheDocument();
    expect(screen.getByText('2026-12-03 · 14:00 – 16:00')).toBeInTheDocument();
    expect(screen.getByText('2 giờ (0.25 ngày phép)')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Phê duyệt/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Từ chối/i })).toBeInTheDocument();
  });
});

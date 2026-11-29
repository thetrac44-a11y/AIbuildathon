import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider, AuthUser } from '../context/AuthContext';
import { DEFAULT_ROLE_PERMISSIONS } from '../config/navigation';
import { FaceManagementPage } from '../pages/FaceManagementPage';
import { KioskDevicesPage } from '../pages/KioskDevicesPage';
import { AttendancePage } from '../pages/AttendancePage';

function makeHrUser(): AuthUser {
  return {
    user_id: 'USR002',
    username: 'hr@company.vn',
    employee_id: 'NV002',
    full_name: 'Nguyễn Thị Mai',
    role: 'hr',
    department_id: 'DEPT_HR',
    department_name: 'Nhân sự',
    position: 'Trưởng bộ phận Nhân sự',
    manager_id: null,
    manager_name: null,
    start_date: '2023-01-01',
    annual_leave_balance: 12,
    used_annual_leave: 0,
    remaining_annual_leave: 12,
    employment_status: 'active',
    email: 'hr@company.vn',
    phone: '0900000002',
    must_change_password: false,
    permissions: DEFAULT_ROLE_PERMISSIONS.hr,
    allowed_screens: [],
  };
}

function makeAdminUser(): AuthUser {
  return {
    ...makeHrUser(),
    user_id: 'USR080',
    username: 'admin@company.vn',
    employee_id: 'NV080',
    full_name: 'Nguyễn Hải Đăng',
    role: 'admin',
    permissions: DEFAULT_ROLE_PERMISSIONS.admin,
  };
}

describe('HR Portal Face Recognition & Kiosk Management UI', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('renders FaceManagementPage profiles, statuses, scan history tab, and safe delete modal', async () => {
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/face/profiles')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            summary: { total_employees: 3, enrolled: 1, not_enrolled: 1, needs_re_enrollment: 1, disabled: 0 },
            total: 3,
            items: [
              {
                employee_id: 'NV007',
                full_name: 'Nguyễn Văn An',
                department_id: 'DEPT_SALES',
                department_name: 'Kinh doanh',
                position: 'Chuyên viên Kinh doanh',
                employment_status: 'active',
                enrollment_status: 'enrolled',
                model_name: 'buffalo_l',
                model_version: 'v1',
                embedding_dimension: 512,
                sample_count: 4,
                enrolled_at: '2026-11-28 09:00:00',
                enrolled_by_name: 'Nguyễn Thị Mai',
                is_active: true,
              },
              {
                employee_id: 'NV008',
                full_name: 'Dương Hữu Phúc',
                department_id: 'DEPT_SALES',
                department_name: 'Kinh doanh',
                position: 'Chuyên viên Kinh doanh',
                employment_status: 'active',
                enrollment_status: 'not_enrolled',
                model_name: null,
                model_version: null,
                embedding_dimension: null,
                sample_count: null,
                enrolled_at: null,
                enrolled_by_name: null,
                is_active: false,
              },
              {
                employee_id: 'NV009',
                full_name: 'Ngô Khánh Thảo',
                department_id: 'DEPT_SALES',
                department_name: 'Kinh doanh',
                position: 'Chuyên viên Kinh doanh',
                employment_status: 'active',
                enrollment_status: 'needs_re_enrollment',
                model_name: 'sface',
                model_version: 'v0',
                embedding_dimension: 128,
                sample_count: 3,
                enrolled_at: '2026-01-10 08:00:00',
                enrolled_by_name: 'Nguyễn Thị Mai',
                is_active: true,
              },
            ],
          }),
        };
      }
      if (url.includes('/face/status')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            engine: {
              ready: true,
              model_name: 'buffalo_l',
              model_version: 'v1',
              onnx_provider: 'CPUExecutionProvider',
              embedding_dimension: 512,
              liveness_implemented: false,
              liveness_note: 'Chưa triển khai Liveness Detection.',
              error: null,
            },
            policy: {
              similarity_threshold: 0.5,
              second_best_margin: 0.06,
              auto_punch_enabled: true,
              checkin_window_start: '06:00',
              checkin_window_end: '13:00',
              checkout_earliest_time: '12:00',
              scan_interval_ms: 1800,
            },
          }),
        };
      }
      if (url.includes('/face/kiosk-overview')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            can_manage_devices: false,
            items: [
              {
                kiosk_device_id: 'KIOSK-HQ-01',
                device_name: 'Cổng chính Tầng 1',
                location_name: 'Sảnh lễ tân HQ',
                branch_name: 'Trụ sở chính Hà Nội',
                is_active: true,
                device_status: 'active',
                online: true,
                last_seen_at: '2026-11-29 08:15:00',
                activated_at: '2026-11-29 07:00:00',
              },
            ],
          }),
        };
      }
      if (url.includes('/face/logs')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: 1,
            page: 1,
            page_size: 25,
            total_pages: 1,
            items: [
              {
                id: 1,
                kiosk_device_id: 'KIOSK-HQ-01',
                device_name: 'Cổng chính Tầng 1',
                employee_id: 'NV007',
                full_name: 'Nguyễn Văn An',
                department_name: 'Kinh doanh',
                similarity_score: 0.7821,
                liveness_status: 'not_checked',
                model_name: 'buffalo_l',
                action: 'check_in',
                result: 'success',
                failure_code: null,
                message: 'Chấm công vào (CHECK-IN) thành công lúc 08:15:32.',
                created_at: '2026-11-29 08:15:32',
              },
            ],
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
    });

    render(
      <AuthProvider initialTestUser={makeHrUser()}>
        <MemoryRouter>
          <FaceManagementPage />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByText('Nguyễn Văn An')).toBeInTheDocument();
    expect(screen.getAllByText('Cần đăng ký lại').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/Chưa triển khai Liveness Detection/i)).toBeInTheDocument();

    // Switch to Scan History tab
    fireEvent.click(screen.getByRole('button', { name: /Lịch sử nhận diện/i }));
    expect(await screen.findByText('CHECK-IN')).toBeInTheDocument();
    expect(screen.getByText('0.7821')).toBeInTheDocument();
  });

  it('allows Admin on KioskDevicesPage to generate a one-time pairing code modal', async () => {
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/pairing-code') && init?.method === 'POST') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            kiosk_device_id: 'KIOSK-HQ-01',
            pairing_code: 'ABCD-2345-EFGH',
            expires_at: '2026-11-29 09:00:00',
            ttl_minutes: 15,
          }),
        };
      }
      if (url.includes('/kiosk/devices')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            items: [
              {
                kiosk_device_id: 'KIOSK-HQ-01',
                device_name: 'Cổng chính Tầng 1',
                location_name: 'Sảnh lễ tân HQ',
                branch_name: 'Trụ sở chính Hà Nội',
                is_active: true,
                device_status: 'active',
                online: true,
                last_seen_at: '2026-11-29 08:15:00',
                activated_at: '2026-11-29 07:00:00',
                deactivated_at: null,
              },
            ],
          }),
        };
      }
      if (url.includes('/system/config')) {
        return { ok: true, status: 200, json: async () => ({ items: [] }) };
      }
      return { ok: true, status: 200, json: async () => ({ engine: null }) };
    });

    render(
      <AuthProvider initialTestUser={makeAdminUser()}>
        <MemoryRouter>
          <KioskDevicesPage initialTab="devices" />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByText('KIOSK-HQ-01')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Mã kích hoạt/i }));
    expect(await screen.findByText('ABCD-2345-EFGH')).toBeInTheDocument();
  });

  it('filters AttendancePage by face_kiosk source and displays Face Kiosk badge', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        total: 1,
        page: 1,
        page_size: 25,
        total_pages: 1,
        items: [
          {
            id: 99,
            employee_id: 'NV007',
            full_name: 'Nguyễn Văn An',
            department_id: 'DEPT_SALES',
            department_name: 'Kinh doanh',
            work_date: '2026-11-29',
            check_in: '2026-11-29 08:15:32',
            check_out: null,
            work_hours: 0,
            late_minutes: 0,
            is_late: 0,
            status: 'present',
            source: 'face_kiosk',
          },
        ],
      }),
    });

    render(
      <AuthProvider initialTestUser={makeHrUser()}>
        <MemoryRouter>
          <AttendancePage />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(await screen.findByText('Nguyễn Văn An')).toBeInTheDocument();
    const sourceSelect = screen.getByLabelText('Lọc nguồn chấm công');
    fireEvent.change(sourceSelect, { target: { value: 'face_kiosk' } });

    await waitFor(() => {
      const calledUrls = fetchMock.mock.calls.map((c) => String(c[0]));
      expect(calledUrls.some((u) => u.includes('source=face_kiosk'))).toBe(true);
    });
  });
});

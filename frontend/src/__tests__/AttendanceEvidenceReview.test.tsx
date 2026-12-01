import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider, AuthUser } from '../context/AuthContext';
import { DEFAULT_ROLE_PERMISSIONS } from '../config/navigation';
import { AppRoutes } from '../App';
import { UserRole } from '../types/navigation';

function makeUser(role: UserRole): AuthUser {
  return {
    user_id: role === 'hr' ? 'USR002' : 'USR007',
    username: `${role}@company.vn`,
    employee_id: role === 'hr' ? 'NV002' : 'NV007',
    full_name: role === 'hr' ? 'Trần Thị HR' : 'Nguyễn Văn An',
    role,
    department_id: role === 'hr' ? 'DEPT_HR' : 'DEPT_SALES',
    department_name: role === 'hr' ? 'Nhân sự' : 'Kinh doanh',
    position: role === 'hr' ? 'Chuyên viên Nhân sự' : 'Nhân viên Kinh doanh',
    manager_id: null,
    manager_name: null,
    start_date: '2024-01-01',
    annual_leave_balance: 12,
    used_annual_leave: 2,
    remaining_annual_leave: 10,
    employment_status: 'active',
    must_change_password: false,
    permissions: DEFAULT_ROLE_PERMISSIONS[role],
    allowed_screens: [],
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Attendance Evidence & Review – Phase 1 UI Verification', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  it('AttendancePage is strictly read-only (zero edit controls for HR) and renders evidence status + signed image drawer', async () => {
    const hrUser = makeUser('hr');
    localStorage.setItem('hr_copilot_token', 'fake-hr-token');

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/auth/me')) return jsonResponse(hrUser);
      if (url.includes('/api/notifications/unread-count')) return jsonResponse({ unread_count: 0 });
      if (url.includes('/api/attendance/101/evidence')) {
        return jsonResponse({
          attendance: {
            id: 101,
            employee_id: 'NV007',
            full_name: 'Nguyễn Văn An',
            department_id: 'DEPT_SALES',
            department_name: 'Kinh doanh',
            work_date: '2026-12-06',
            check_in: '2026-12-06 08:20:00',
            check_out: '2026-12-06 17:00:00',
            work_hours: 7.7,
            late_minutes: 0,
            is_late: 0,
            status: 'present',
            source: 'face_kiosk',
            is_immutable: true,
          },
          evidence: [
            {
              evidence_id: 901,
              attendance_id: 101,
              employee_id: 'NV007',
              event_type: 'check_in',
              evidence_type: 'face_snapshot',
              mime_type: 'image/jpeg',
              file_size_bytes: 24576,
              trigger_reason: 'ALERT:R7',
              upload_status: 'available',
              consent_verified: true,
              captured_at: '2026-12-06 08:20:01',
              expires_at: '2027-03-06 08:20:01',
              signed_url: '/api/attendance-evidence/media/signed-token-demo',
              signed_url_expires_at: '2026-12-06T08:22:01Z',
              signed_url_ttl_seconds: 120,
            },
          ],
          anomalies: [
            {
              anomaly_id: 501,
              rule_code: 'R7',
              anomaly_type: 'weekend_unscheduled',
              severity: 'medium',
              period: '2026-12',
              explanation: 'Chấm công ngày Chủ Nhật chưa có lịch làm thêm.',
              workflow_status: 'PENDING_REVIEW',
            },
          ],
        });
      }
      if (url.includes('/api/attendance?')) {
        return jsonResponse({
          total: 4,
          page: 1,
          page_size: 25,
          total_pages: 1,
          items: [
            {
              id: 101,
              employee_id: 'NV007',
              full_name: 'Nguyễn Văn An',
              department_id: 'DEPT_SALES',
              department_name: 'Kinh doanh',
              work_date: '2026-12-06',
              check_in: '2026-12-06 08:20:00',
              check_out: '2026-12-06 17:00:00',
              work_hours: 7.7,
              late_minutes: 0,
              is_late: 0,
              status: 'present',
              source: 'face_kiosk',
              evidence_status: 'available',
              evidence_count: 1,
              anomaly_count: 1,
              is_immutable: true,
            },
            {
              id: 102,
              employee_id: 'NV008',
              full_name: 'Lê Thị Bình',
              department_id: 'DEPT_SALES',
              department_name: 'Kinh doanh',
              work_date: '2026-12-07',
              check_in: '2026-12-07 08:15:00',
              check_out: '2026-12-07 17:30:00',
              work_hours: 8.2,
              late_minutes: 0,
              is_late: 0,
              status: 'present',
              source: 'face_kiosk',
              evidence_status: 'none',
              evidence_count: 0,
              anomaly_count: 0,
              is_immutable: true,
            },
            {
              id: 103,
              employee_id: 'NV009',
              full_name: 'Phạm Minh Cường',
              department_id: 'DEPT_TECH',
              department_name: 'Kỹ thuật',
              work_date: '2026-12-06',
              check_in: '2026-12-06 09:05:00',
              check_out: null,
              work_hours: 0,
              late_minutes: 35,
              is_late: 1,
              status: 'present',
              source: 'face_kiosk',
              evidence_status: 'failed',
              evidence_count: 1,
              anomaly_count: 1,
              is_immutable: true,
            },
            {
              id: 104,
              employee_id: 'NV010',
              full_name: 'Hoàng Thu Dung',
              department_id: 'DEPT_HR',
              department_name: 'Nhân sự',
              work_date: '2026-06-05',
              check_in: '2026-06-05 09:00:00',
              check_out: '2026-06-05 17:30:00',
              work_hours: 7.5,
              late_minutes: 30,
              is_late: 1,
              status: 'present',
              source: 'face_kiosk',
              evidence_status: 'expired',
              evidence_count: 1,
              anomaly_count: 0,
              is_immutable: true,
            },
          ],
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <AuthProvider initialTestUser={hrUser}>
        <MemoryRouter initialEntries={['/attendance']}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    // Wait for table and evidence status badges
    await waitFor(() => {
      expect(screen.getByText('Có bằng chứng')).toBeTruthy();
      expect(screen.getByText('Không có')).toBeTruthy();
      expect(screen.getByText('Lỗi lưu ảnh')).toBeTruthy();
      expect(screen.getByText('Hết hạn / Đã xóa')).toBeTruthy();
    });

    // Strict immutability check: NO edit buttons anywhere on AttendancePage!
    expect(screen.queryByRole('button', { name: /chỉnh sửa|điều chỉnh công|sửa chấm công/i })).toBeNull();

    // Open read-only detail drawer for NV007
    fireEvent.click(screen.getByText('Nguyễn Văn An'));

    await waitFor(() => {
      const img = screen.getByRole('img', { name: /Ảnh bằng chứng/i }) as HTMLImageElement;
      expect(img.getAttribute('src')).toContain('/api/attendance-evidence/media/signed-token-demo');
    });

    // Verify immutability banner & ZERO edit inputs inside drawer
    expect(screen.getByText(/Dữ liệu chấm công gốc bất biến/i)).toBeTruthy();
    expect(screen.queryByLabelText(/giờ vào|check-in/i)).toBeNull();
    expect(screen.queryByRole('button', { name: /lưu điều chỉnh|cập nhật chấm công/i })).toBeNull();
  });

  it('AnomaliesPage supports 6-state HR review workflow, HR-only internal note, linked evidence & explanation request', async () => {
    const hrUser = makeUser('hr');
    localStorage.setItem('hr_copilot_token', 'fake-hr-token');

    let reviewPayload: Record<string, unknown> | null = null;
    let requestExpPayload: Record<string, unknown> | null = null;

    const anomalyRecord = {
      anomaly_id: 501,
      period: '2026-12',
      scope_type: 'employee',
      employee_id: 'NV007',
      full_name: 'Nguyễn Văn An',
      department_id: 'DEPT_SALES',
      department_name: 'Kinh doanh',
      rule_code: 'R7',
      anomaly_type: 'weekend_unscheduled',
      severity: 'medium',
      explanation: 'Chấm công ngày Chủ Nhật chưa có lịch phân công.',
      evidence_data: { rule_code: 'R7', work_date: '2026-12-06', sample_dates: ['2026-12-06'] },
      review_status: 'open',
      workflow_status: 'PENDING_REVIEW',
      reviewed_by: null,
      reviewed_at: null,
      review_note: null,
      internal_note: null,
      conclusion_reason: null,
      assigned_reviewer_user_id: null,
      assigned_reviewer_name: null,
      explanation_request_note: null,
      employee_explanation: null,
      evidence_status: 'available',
      evidence_count: 1,
      can_review: true,
      can_request_explanation: true,
      can_submit_explanation: false,
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/auth/me')) return jsonResponse(hrUser);
      if (url.includes('/api/notifications/unread-count')) return jsonResponse({ unread_count: 0 });
      if (url.includes('/api/attendance-review/reviewers')) {
        return jsonResponse({
          items: [
            { user_id: 'USR002', full_name: 'Trần Thị HR', role: 'hr', department_name: 'Nhân sự' },
          ],
        });
      }
      if (url.includes('/api/anomalies/501/evidence')) {
        return jsonResponse({
          anomaly_id: 501,
          attendance_records: [
            {
              id: 101,
              employee_id: 'NV007',
              work_date: '2026-12-06',
              check_in: '2026-12-06 08:20:00',
              check_out: '2026-12-06 17:00:00',
              work_hours: 7.7,
              status: 'present',
              source: 'face_kiosk',
            },
          ],
          evidence: [
            {
              evidence_id: 901,
              attendance_id: 101,
              employee_id: 'NV007',
              event_type: 'check_in',
              evidence_type: 'face_snapshot',
              mime_type: 'image/jpeg',
              file_size_bytes: 20480,
              trigger_reason: 'ALERT:R7',
              upload_status: 'available',
              consent_verified: true,
              captured_at: '2026-12-06 08:20:01',
              expires_at: '2027-03-06 08:20:01',
              signed_url: '/api/attendance-evidence/media/signed-r7',
              signed_url_expires_at: '2026-12-06T08:22:01Z',
              signed_url_ttl_seconds: 120,
            },
          ],
        });
      }
      if (url.includes('/api/attendance-review/audit-history')) {
        return jsonResponse({
          total: 1,
          items: [
            {
              audit_id: 1,
              actor_user_id: 'USR002',
              actor_name: 'Trần Thị HR',
              actor_role: 'hr',
              action: 'evidence_viewed',
              anomaly_id: 501,
              attendance_id: 101,
              evidence_id: 901,
              previous_status: null,
              new_status: null,
              note: 'Xem bằng chứng check_in',
              created_at: '2026-12-06 09:00:00',
            },
          ],
        });
      }
      if (url.includes('/api/anomalies/501/request-explanation') && init?.method === 'POST') {
        requestExpPayload = JSON.parse(String(init.body || '{}'));
        return jsonResponse({ status: 'ok', workflow_status: 'WAITING_EMPLOYEE', requested_at: '2026-12-06 09:10:00' });
      }
      if (url.includes('/api/anomalies/501/review') && init?.method === 'POST') {
        reviewPayload = JSON.parse(String(init.body || '{}'));
        return jsonResponse({
          status: 'ok',
          anomaly: { ...anomalyRecord, workflow_status: 'IN_REVIEW', internal_note: String(reviewPayload?.internal_note ?? '') },
        });
      }
      if (url.endsWith('/api/anomalies/501')) {
        return jsonResponse(anomalyRecord);
      }
      if (url.includes('/api/anomalies')) {
        return jsonResponse({
          total: 1,
          can_review: true,
          summary: { total: 1, open: 1, confirmed: 0, dismissed: 0, high: 0, medium: 1, low: 0 },
          items: [anomalyRecord],
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <AuthProvider initialTestUser={hrUser}>
        <MemoryRouter initialEntries={['/anomalies']}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText(/Nguyễn Văn An/)).toBeTruthy();
      expect(screen.getByText('Có bằng chứng')).toBeTruthy();
    });

    fireEvent.click(screen.getByText(/Nguyễn Văn An/));

    // Linked read-only attendance + evidence image + 6-state selector + HR-only internal note
    await waitFor(() => {
      expect(screen.getByText(/Chỉ đọc · Không thay đổi công gốc/i)).toBeTruthy();
      expect(screen.getByRole('img', { name: /Ảnh bằng chứng/i })).toBeTruthy();
      expect(screen.getByLabelText(/Trạng thái xem xét/i)).toBeTruthy();
      expect(screen.getByLabelText(/Ghi chú nội bộ HR/i)).toBeTruthy();
    });

    // HR sends explanation request
    fireEvent.change(screen.getByLabelText(/Gửi yêu cầu giải trình tới nhân viên/i), {
      target: { value: 'Vui lòng giải trình lý do làm việc Chủ Nhật.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Yêu cầu giải trình/i }));
    await waitFor(() => {
      expect(requestExpPayload).toEqual({
        request_note: 'Vui lòng giải trình lý do làm việc Chủ Nhật.',
      });
    });

    // HR updates 6-state workflow + internal note
    fireEvent.change(screen.getByLabelText(/Trạng thái xem xét/i), { target: { value: 'IN_REVIEW' } });
    fireEvent.change(screen.getByLabelText(/Ghi chú nội bộ HR/i), {
      target: { value: 'Ghi chú nội bộ đối chiếu camera' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Lưu trạng thái xem xét/i }));
    await waitFor(() => {
      expect(reviewPayload).toMatchObject({
        workflow_status: 'IN_REVIEW',
        internal_note: 'Ghi chú nội bộ đối chiếu camera',
      });
    });
  });

  it('Employee on AnomaliesPage can submit own explanation, NEVER sees HR internal notes or audit tab', async () => {
    const empUser = makeUser('employee');
    localStorage.setItem('hr_copilot_token', 'fake-emp-token');

    let submittedPayload: Record<string, unknown> | null = null;

    const empAnomaly = {
      anomaly_id: 501,
      period: '2026-12',
      scope_type: 'employee',
      employee_id: 'NV007',
      full_name: 'Nguyễn Văn An',
      department_id: 'DEPT_SALES',
      department_name: 'Kinh doanh',
      rule_code: 'R7',
      anomaly_type: 'weekend_unscheduled',
      severity: 'medium',
      explanation: 'Chấm công ngày Chủ Nhật chưa có lịch phân công.',
      evidence_data: { rule_code: 'R7', work_date: '2026-12-06' },
      review_status: 'open',
      workflow_status: 'WAITING_EMPLOYEE',
      reviewed_by: null,
      reviewed_at: null,
      review_note: null,
      internal_note: null,
      explanation_request_note: 'HR đề nghị bạn giải trình lý do đi làm Chủ Nhật.',
      explanation_requested_by_name: 'Trần Thị HR',
      explanation_requested_at: '2026-12-06 09:00:00',
      employee_explanation: null,
      evidence_status: 'available',
      evidence_count: 1,
      can_review: false,
      can_request_explanation: false,
      can_submit_explanation: true,
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/auth/me')) return jsonResponse(empUser);
      if (url.includes('/api/notifications/unread-count')) return jsonResponse({ unread_count: 0 });
      if (url.includes('/api/anomalies/501/evidence')) {
        return jsonResponse({ anomaly_id: 501, attendance_records: [], evidence: [] });
      }
      if (url.includes('/api/anomalies/501/explanation') && init?.method === 'POST') {
        submittedPayload = JSON.parse(String(init.body || '{}'));
        return jsonResponse({ status: 'ok', workflow_status: 'IN_REVIEW', explained_at: '2026-12-06 10:00:00' });
      }
      if (url.endsWith('/api/anomalies/501')) {
        return jsonResponse(empAnomaly);
      }
      if (url.includes('/api/anomalies')) {
        return jsonResponse({
          total: 1,
          can_review: false,
          summary: { total: 1, open: 1, confirmed: 0, dismissed: 0, high: 0, medium: 1, low: 0 },
          items: [empAnomaly],
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <AuthProvider initialTestUser={empUser}>
        <MemoryRouter initialEntries={['/anomalies']}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('NV007')).toBeTruthy();
    });

    // Audit tab MUST be hidden for employee
    expect(screen.queryByRole('link', { name: /Lịch sử kiểm toán/i })).toBeNull();

    fireEvent.click(screen.getByText('NV007'));

    await waitFor(() => {
      expect(screen.getByText(/HR đề nghị bạn giải trình/i)).toBeTruthy();
      expect(screen.getByLabelText(/Nội dung giải trình của bạn/i)).toBeTruthy();
    });

    // STRICT SECURITY: Zero HR internal note field & zero attendance edit controls for employee!
    expect(screen.queryByLabelText(/Ghi chú nội bộ/i)).toBeNull();
    expect(screen.queryByLabelText(/Trạng thái xem xét/i)).toBeNull();

    fireEvent.change(screen.getByLabelText(/Nội dung giải trình của bạn/i), {
      target: { value: 'Tôi đến hoàn thiện hồ sơ khách hàng gấp theo yêu cầu Trưởng phòng.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Gửi giải trình/i }));

    await waitFor(() => {
      expect(submittedPayload).toEqual({
        explanation: 'Tôi đến hoàn thiện hồ sơ khách hàng gấp theo yêu cầu Trưởng phòng.',
      });
    });
  });

  it('AttendanceReviewAuditPage renders append-only audit rows and supports retention purge', async () => {
    const hrUser = makeUser('hr');
    localStorage.setItem('hr_copilot_token', 'fake-hr-token');

    let purgeCalled = false;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/auth/me')) return jsonResponse(hrUser);
      if (url.includes('/api/notifications/unread-count')) return jsonResponse({ unread_count: 0 });
      if (url.includes('/api/attendance-evidence/retention/purge') && init?.method === 'POST') {
        purgeCalled = true;
        return jsonResponse({ purged_count: 2, failed_count: 0, purged_evidence_ids: [11, 12] });
      }
      if (url.includes('/api/attendance-review/audit-history')) {
        return jsonResponse({
          total: 2,
          items: [
            {
              audit_id: 10,
              actor_user_id: 'USR002',
              actor_username: 'hr@company.vn',
              actor_name: 'Trần Thị HR',
              actor_role: 'hr',
              action: 'attendance_edit_blocked',
              anomaly_id: null,
              rule_code: null,
              attendance_id: 101,
              work_date: '2026-12-06',
              target_employee_id: 'NV007',
              target_employee_name: 'Nguyễn Văn An',
              evidence_id: null,
              previous_status: null,
              new_status: null,
              note: 'Chặn yêu cầu chỉnh sửa bản ghi chấm công gốc',
              created_at: '2026-12-06 09:05:00',
            },
            {
              audit_id: 9,
              actor_user_id: 'USR002',
              actor_username: 'hr@company.vn',
              actor_name: 'Trần Thị HR',
              actor_role: 'hr',
              action: 'evidence_viewed',
              anomaly_id: 501,
              rule_code: 'R7',
              attendance_id: 101,
              work_date: '2026-12-06',
              target_employee_id: 'NV007',
              target_employee_name: 'Nguyễn Văn An',
              evidence_id: 901,
              previous_status: null,
              new_status: null,
              note: 'Xem bằng chứng check_in (TTL 120s)',
              created_at: '2026-12-06 09:01:00',
            },
          ],
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <AuthProvider initialTestUser={hrUser}>
        <MemoryRouter initialEntries={['/attendance/audit']}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Chặn sửa công gốc')).toBeTruthy();
      expect(screen.getByText('Xem bằng chứng')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Dọn bằng chứng hết hạn/i }));
    await waitFor(() => {
      expect(purgeCalled).toBe(true);
    });
  });
});

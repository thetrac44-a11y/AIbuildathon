import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { AuthProvider, AuthUser } from '../context/AuthContext';
import { DEFAULT_ROLE_PERMISSIONS } from '../config/navigation';
import { AppShell } from '../components/layout/AppShell';
import { UserRole } from '../types/navigation';

function makeUser(role: UserRole = 'hr'): AuthUser {
  return {
    user_id: `USR-${role.toUpperCase()}`,
    username: `${role}@company.vn`,
    employee_id: role === 'admin' ? 'NV080' : role === 'manager' ? 'NV001' : 'NV002',
    full_name: role === 'admin' ? 'Nguyễn Hải Đăng' : 'Nguyễn Thị Mai',
    role,
    department_id: 'DEPT_HR',
    department_name: 'Nhân sự',
    position: role === 'admin' ? 'Quản trị viên Hệ thống' : 'Trưởng phòng Nhân sự',
    manager_id: null,
    manager_name: null,
    start_date: '2024-01-01',
    annual_leave_balance: 12,
    used_annual_leave: 0,
    remaining_annual_leave: 12,
    employment_status: 'active',
    email: `${role}@company.vn`,
    phone: '0901234567',
    must_change_password: false,
    permissions: DEFAULT_ROLE_PERMISSIONS[role],
    allowed_screens: [],
  };
}

const LocationProbe: React.FC = () => {
  const loc = useLocation();
  return <div data-testid="current-location">{`${loc.pathname}${loc.search}`}</div>;
};

function renderShell(role: UserRole = 'hr', initialPath = '/dashboard') {
  return render(
    <AuthProvider initialTestUser={makeUser(role)}>
      <MemoryRouter initialEntries={[initialPath]}>
        <AppShell>
          <Routes>
            <Route path="*" element={<LocationProbe />} />
          </Routes>
        </AppShell>
      </MemoryRouter>
    </AuthProvider>
  );
}

const SAMPLE_NOTIFICATIONS = [
  {
    id: 101,
    recipient_user_id: 'USR-HR',
    event_type: 'leave_created',
    title: 'Đơn nghỉ phép mới cần duyệt (#42)',
    message: 'Lê Minh Nhân Viên (NV007) vừa gửi đơn nghỉ phép năm từ 2026-11-10 đến 2026-11-11 (2 ngày).',
    link_path: '/leaves?request_id=42',
    entity_type: 'leave_request',
    entity_id: '42',
    priority: 'normal',
    is_read: false,
    read_at: null,
    created_at: '2026-11-28 18:30:00',
  },
  {
    id: 102,
    recipient_user_id: 'USR-HR',
    event_type: 'anomaly_detected',
    title: 'Cảnh báo R5 – Nghỉ trùng cụm phòng ban (Mức Cao)',
    message: 'Phòng Kinh doanh có 5/14 nhân sự nghỉ cùng ngày 2026-10-15.',
    link_path: '/anomalies/15',
    entity_type: 'anomaly',
    entity_id: '15',
    priority: 'high',
    is_read: false,
    read_at: null,
    created_at: '2026-11-28 18:10:00',
  },
  {
    id: 103,
    recipient_user_id: 'USR-HR',
    event_type: 'attendance_updated',
    title: 'Cập nhật chấm công nhân viên NV007',
    message: 'Đã điều chỉnh giờ chấm công ngày 2026-10-10.',
    link_path: '/attendance',
    entity_type: 'attendance',
    entity_id: '88',
    priority: 'normal',
    is_read: true,
    read_at: '2026-11-28 17:50:00',
    created_at: '2026-11-28 17:45:00',
  },
];

describe('Sprint 3 – NotificationBell & AppShell Notification Center', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows red unread badge, opens dropdown with items, and marks single item as read', async () => {
    let unread = 2;
    let items = SAMPLE_NOTIFICATIONS.map((x) => ({ ...x }));

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/notifications/unread-count')) {
        return { ok: true, status: 200, json: async () => ({ unread_count: unread }) };
      }
      if (url.includes('/notifications/101/read') && method === 'PATCH') {
        items = items.map((n) => (n.id === 101 ? { ...n, is_read: true, read_at: '2026-11-28 18:45:00' } : n));
        unread = items.filter((n) => !n.is_read).length;
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: 'ok',
            notification: items.find((n) => n.id === 101),
            unread_count: unread,
          }),
        };
      }
      if (url.includes('/notifications')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: items.length,
            unread_count: unread,
            page: 1,
            page_size: 15,
            total_pages: 1,
            has_more: false,
            items,
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });
    vi.stubGlobal('fetch', fetchMock);

    renderShell('hr');

    const badge = await screen.findByTestId('notification-unread-badge');
    expect(badge).toHaveTextContent('2');

    // Open dropdown
    const bellBtn = screen.getByRole('button', { name: /Thông báo \(2 chưa đọc\)/i });
    fireEvent.click(bellBtn);

    const dialog = await screen.findByTestId('notification-dropdown');
    expect(within(dialog).getByText('Đơn nghỉ phép mới cần duyệt (#42)')).toBeInTheDocument();
    expect(within(dialog).getByText('Cảnh báo R5 – Nghỉ trùng cụm phòng ban (Mức Cao)')).toBeInTheDocument();
    expect(within(dialog).getByText('Ưu tiên cao')).toBeInTheDocument();

    // Responsive classes prevent mobile/tablet/desktop overflow
    expect(dialog.className).toContain('fixed');
    expect(dialog.className).toContain('inset-x-3');
    expect(dialog.className).toContain('lg:absolute');
    expect(dialog.className).toContain('max-w-[calc(100vw-1.5rem)]');

    // Mark single item 101 as read without navigating away
    const item101 = within(dialog).getByTestId('notification-item-101');
    fireEvent.click(within(item101).getByRole('button', { name: 'Đánh dấu đã đọc' }));

    await waitFor(() => {
      expect(screen.getByTestId('notification-unread-badge')).toHaveTextContent('1');
    });
    expect(within(item101).getByText('Đã đọc')).toBeInTheDocument();
    expect(screen.getByTestId('current-location')).toHaveTextContent('/dashboard');
  });

  it('supports mark-all-read and clicking a notification navigates to link_path', async () => {
    let unread = 2;
    let items = SAMPLE_NOTIFICATIONS.map((x) => ({ ...x }));

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/notifications/unread-count')) {
        return { ok: true, status: 200, json: async () => ({ unread_count: unread }) };
      }
      if (url.includes('/notifications/read-all') && method === 'POST') {
        items = items.map((n) => ({ ...n, is_read: true, read_at: '2026-11-28 18:46:00' }));
        unread = 0;
        return {
          ok: true,
          status: 200,
          json: async () => ({ status: 'ok', updated_count: 2, unread_count: 0 }),
        };
      }
      if (url.includes('/notifications/102/read') && method === 'PATCH') {
        items = items.map((n) => (n.id === 102 ? { ...n, is_read: true, read_at: '2026-11-28 18:46:00' } : n));
        unread = items.filter((n) => !n.is_read).length;
        return {
          ok: true,
          status: 200,
          json: async () => ({ status: 'ok', notification: items[1], unread_count: unread }),
        };
      }
      if (url.includes('/notifications')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: items.length,
            unread_count: unread,
            page: 1,
            page_size: 15,
            total_pages: 1,
            has_more: false,
            items,
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });
    vi.stubGlobal('fetch', fetchMock);

    renderShell('hr');
    await screen.findByTestId('notification-unread-badge');

    // Open dropdown and click item 102 -> navigates to /anomalies/15 and marks read
    fireEvent.click(screen.getByRole('button', { name: /Thông báo/i }));
    const item102 = await screen.findByTestId('notification-item-102');
    fireEvent.click(item102);

    await waitFor(() => {
      expect(screen.getByTestId('current-location')).toHaveTextContent('/anomalies/15');
    });
    expect(screen.queryByTestId('notification-dropdown')).not.toBeInTheDocument();

    // Re-open dropdown and click "Đánh dấu tất cả đã đọc"
    fireEvent.click(screen.getByRole('button', { name: /Thông báo/i }));
    const readAllBtn = await screen.findByRole('button', { name: /Đánh dấu tất cả đã đọc/i });
    fireEvent.click(readAllBtn);

    await waitFor(() => {
      expect(screen.queryByTestId('notification-unread-badge')).not.toBeInTheDocument();
    });
  });

  it('handles empty state, error state with retry, and works cleanly for Admin without breaking sidebar', async () => {
    let failFirstList = true;

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/notifications/unread-count')) {
        return { ok: true, status: 200, json: async () => ({ unread_count: 0 }) };
      }
      if (url.includes('/notifications')) {
        if (failFirstList) {
          failFirstList = false;
          return {
            ok: false,
            status: 500,
            json: async () => ({ detail: 'Không thể kết nối dịch vụ thông báo.' }),
          };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: 0,
            unread_count: 0,
            page: 1,
            page_size: 15,
            total_pages: 1,
            has_more: false,
            items: [],
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });
    vi.stubGlobal('fetch', fetchMock);

    renderShell('admin', '/admin/system');

    // Sidebar remains completely intact for Admin
    const nav = screen.getByRole('navigation', { name: 'Điều hướng chính' });
    expect(within(nav).getByRole('link', { name: 'System Dashboard' })).toBeInTheDocument();
    expect(within(nav).getByRole('link', { name: 'Quản lý tài khoản' })).toBeInTheDocument();

    // Admin has NotificationBell too (no badge when unread = 0)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByTestId('notification-unread-badge')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Thông báo' }));
    const errBox = await screen.findByTestId('notification-error');
    expect(within(errBox).getByText('Không thể kết nối dịch vụ thông báo.')).toBeInTheDocument();

    // Retry loads empty state cleanly
    fireEvent.click(within(errBox).getByRole('button', { name: 'Thử lại' }));
    const emptyBox = await screen.findByTestId('notification-empty');
    expect(within(emptyBox).getByText('Chưa có thông báo nào')).toBeInTheDocument();
  });
});

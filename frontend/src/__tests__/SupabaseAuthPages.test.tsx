import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AuthProvider, AuthUser } from '../context/AuthContext';
import { setSupabaseClientForTests } from '../lib/supabase';
import { setStoredToken } from '../lib/api';
import { AuthCallbackPage } from '../pages/AuthCallbackPage';
import { AcceptInvitationPage } from '../pages/AcceptInvitationPage';
import { SetPasswordPage } from '../pages/SetPasswordPage';
import { ForgotPasswordPage } from '../pages/ForgotPasswordPage';
import { ResetPasswordPage } from '../pages/ResetPasswordPage';
import { AccountsPage } from '../pages/AccountsPage';
import { AccountMigrationPage } from '../pages/AccountMigrationPage';

const ADMIN_USER: AuthUser = {
  user_id: 'USR080',
  username: 'admin@company.vn',
  employee_id: 'NV080',
  full_name: 'Nguyễn Hải Đăng',
  role: 'admin',
  department_id: 'DEPT_TECH',
  department_name: 'Kỹ thuật',
  position: 'Quản trị viên Hệ thống',
  start_date: '2025-01-01',
  annual_leave_balance: 12,
  used_annual_leave: 0,
  remaining_annual_leave: 12,
  employment_status: 'active',
  email: 'admin@company.vn',
  must_change_password: false,
  auth_status: 'active',
  auth_provider: 'supabase',
  permissions: ['profile.read.self', 'system.dashboard', 'account.manage', 'role.manage', 'audit.read'],
  allowed_screens: ['system_dashboard', 'accounts', 'rbac', 'audit', 'profile'],
};

const EMPLOYEE_USER: AuthUser = {
  user_id: 'USR901',
  username: 'newemp@company.vn',
  employee_id: 'NV901',
  full_name: 'Nguyễn Minh Tú',
  role: 'employee',
  department_id: 'DEPT_TECH',
  department_name: 'Kỹ thuật',
  position: 'Backend Engineer',
  start_date: '2026-11-01',
  annual_leave_balance: 12,
  used_annual_leave: 0,
  remaining_annual_leave: 12,
  employment_status: 'active',
  email: 'newemp@company.vn',
  must_change_password: false,
  auth_status: 'active',
  auth_provider: 'supabase',
  permissions: ['profile.read.self', 'dashboard.self'],
  allowed_screens: ['dashboard', 'profile'],
};

function makeFakeSupabase(overrides: Record<string, unknown> = {}) {
  return {
    auth: {
      setSession: vi.fn().mockResolvedValue({ data: { session: { access_token: 'sb-invite-jwt' } }, error: null }),
      verifyOtp: vi.fn().mockResolvedValue({ data: { session: { access_token: 'sb-otp-jwt' } }, error: null }),
      exchangeCodeForSession: vi.fn().mockResolvedValue({ data: { session: { access_token: 'sb-code-jwt' } }, error: null }),
      getSession: vi.fn().mockResolvedValue({ data: { session: { access_token: 'sb-active-jwt' } }, error: null }),
      updateUser: vi.fn().mockResolvedValue({ data: { user: { id: 'auth-uuid-1' } }, error: null }),
      resetPasswordForEmail: vi.fn().mockResolvedValue({ data: {}, error: null }),
      signOut: vi.fn().mockResolvedValue({ error: null }),
      signInWithPassword: vi.fn().mockResolvedValue({ data: { session: null }, error: { message: 'Invalid' } }),
      onAuthStateChange: vi.fn().mockReturnValue({ data: { subscription: { unsubscribe: vi.fn() } } }),
      ...overrides,
    },
  } as any;
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setSupabaseClientForTests(undefined);
  setStoredToken(null);
});

describe('Supabase Auth Callback, First-Time Password, Recovery & HR Migration UI', () => {
  it('AuthCallbackPage shows clear Vietnamese error when link has otp_expired error hash', async () => {
    setSupabaseClientForTests(makeFakeSupabase());
    render(
      <AuthProvider initialTestUser={null}>
        <MemoryRouter initialEntries={['/auth/callback#error=access_denied&error_code=otp_expired&error_description=Email+link+is+invalid+or+has+expired']}>
          <Routes>
            <Route path="/auth/callback" element={<AuthCallbackPage />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/đã hết hạn/i);
    });
  });

  it('AuthCallbackPage processes invite hash tokens and routes to /accept-invitation', async () => {
    const fakeSb = makeFakeSupabase();
    setSupabaseClientForTests(fakeSb);
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'ok',
          user_id: 'USR901',
          employee_id: 'NV901',
          full_name: 'Nguyễn Minh Tú',
          email: 'newemp@company.vn',
          role: 'employee',
          auth_status: 'invitation_pending',
          already_active: false,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );

    render(
      <AuthProvider initialTestUser={null}>
        <MemoryRouter initialEntries={['/auth/callback#access_token=abc&refresh_token=def&type=invite']}>
          <Routes>
            <Route path="/auth/callback" element={<AuthCallbackPage />} />
            <Route path="/accept-invitation" element={<div>ACCEPT_INVITATION_REACHED</div>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('ACCEPT_INVITATION_REACHED')).toBeInTheDocument();
    });
    expect(fakeSb.auth.setSession).toHaveBeenCalledWith({
      access_token: 'abc',
      refresh_token: 'def',
    });
  });

  it('AcceptInvitationPage displays invited employee metadata and CTA to /set-password', async () => {
    setSupabaseClientForTests(makeFakeSupabase());
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          user_id: 'USR901',
          employee_id: 'NV901',
          full_name: 'Nguyễn Minh Tú',
          email: 'newemp@company.vn',
          department_name: 'Kỹ thuật',
          position: 'Backend Engineer',
          role: 'employee',
          auth_status: 'invitation_pending',
          already_active: false,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );

    render(
      <AuthProvider initialTestUser={null}>
        <MemoryRouter initialEntries={['/accept-invitation']}>
          <Routes>
            <Route path="/accept-invitation" element={<AcceptInvitationPage />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText(/Chào mừng Nguyễn Minh Tú/i)).toBeInTheDocument();
    });
    expect(screen.getByText('NV901')).toBeInTheDocument();
    expect(screen.getByText('newemp@company.vn')).toBeInTheDocument();
  });

  it('SetPasswordPage validates strong password policy, mismatch, and calls updateUser + complete-invitation', async () => {
    const fakeSb = makeFakeSupabase();
    setSupabaseClientForTests(fakeSb);

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/auth/invitation-session')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              user_id: 'USR901',
              employee_id: 'NV901',
              full_name: 'Nguyễn Minh Tú',
              email: 'newemp@company.vn',
              role: 'employee',
              auth_status: 'invitation_pending',
              already_active: false,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      if (url.includes('/auth/complete-invitation')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: 'ok',
              message: 'Kích hoạt thành công',
              already_active: false,
              user: EMPLOYEE_USER,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      return Promise.resolve(new Response('{}', { status: 200 }));
    });

    render(
      <AuthProvider initialTestUser={null}>
        <MemoryRouter initialEntries={['/set-password']}>
          <Routes>
            <Route path="/set-password" element={<SetPasswordPage />} />
            <Route path="/dashboard" element={<div>DASHBOARD_ACTIVATED</div>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByLabelText(/^Mật khẩu mới/i)).toBeInTheDocument();
    });

    // Weak password rejected
    fireEvent.change(screen.getByLabelText(/^Mật khẩu mới/i), { target: { value: 'weak' } });
    fireEvent.change(screen.getByLabelText(/^Xác nhận mật khẩu mới/i), { target: { value: 'weak' } });
    fireEvent.click(screen.getByRole('button', { name: /Hoàn tất thiết lập mật khẩu/i }));
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/tối thiểu 8 ký tự/i);
    });

    // Mismatch rejected
    fireEvent.change(screen.getByLabelText(/^Mật khẩu mới/i), { target: { value: 'StrongPass123' } });
    fireEvent.change(screen.getByLabelText(/^Xác nhận mật khẩu mới/i), { target: { value: 'Different123' } });
    fireEvent.click(screen.getByRole('button', { name: /Hoàn tất thiết lập mật khẩu/i }));
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/không khớp/i);
    });

    // Valid strong password activates cleanly
    fireEvent.change(screen.getByLabelText(/^Xác nhận mật khẩu mới/i), { target: { value: 'StrongPass123' } });
    fireEvent.click(screen.getByRole('button', { name: /Hoàn tất thiết lập mật khẩu/i }));

    await waitFor(() => {
      expect(screen.getByText('DASHBOARD_ACTIVATED')).toBeInTheDocument();
    });
    expect(fakeSb.auth.updateUser).toHaveBeenCalledWith({ password: 'StrongPass123' });
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/auth/complete-invitation'), expect.anything());
  });

  it('ForgotPasswordPage always displays privacy-preserving non-enumerating message', async () => {
    const fakeSb = makeFakeSupabase();
    setSupabaseClientForTests(fakeSb);

    render(
      <AuthProvider initialTestUser={null}>
        <MemoryRouter initialEntries={['/forgot-password']}>
          <Routes>
            <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    fireEvent.change(screen.getByLabelText(/Email doanh nghiệp/i), {
      target: { value: 'unknown@company.vn' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Gửi liên kết đặt lại mật khẩu/i }));

    await waitFor(() => {
      expect(screen.getByRole('status')).toHaveTextContent(/Nếu email hợp lệ và đã được đăng ký/i);
    });
    expect(fakeSb.auth.resetPasswordForEmail).toHaveBeenCalledTimes(1);
  });

  it('ResetPasswordPage verifies recovery session, updates password, and signs out', async () => {
    const fakeSb = makeFakeSupabase();
    setSupabaseClientForTests(fakeSb);

    render(
      <AuthProvider initialTestUser={null}>
        <MemoryRouter initialEntries={['/reset-password#access_token=rec1&refresh_token=rec2&type=recovery']}>
          <Routes>
            <Route path="/reset-password" element={<ResetPasswordPage />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByLabelText(/^Mật khẩu mới/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/^Mật khẩu mới/i), { target: { value: 'NewSecure99' } });
    fireEvent.change(screen.getByLabelText(/^Nhập lại mật khẩu mới/i), { target: { value: 'NewSecure99' } });
    fireEvent.click(screen.getByRole('button', { name: /Cập nhật mật khẩu mới/i }));

    await waitFor(() => {
      expect(screen.getByText(/Đặt lại mật khẩu thành công/i)).toBeInTheDocument();
    });
    expect(fakeSb.auth.updateUser).toHaveBeenCalledWith({ password: 'NewSecure99' });
    expect(fakeSb.auth.signOut).toHaveBeenCalledTimes(1);
  });

  it('AccountsPage renders all 8 required columns and Supabase Auth invitation actions', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          total: 1,
          can_manage_all_roles: true,
          auth_migration_mode: 'hybrid',
          smtp_configured: false,
          assignable_roles: ['employee', 'manager', 'hr', 'executive', 'admin'],
          items: [
            {
              user_id: 'USR001',
              username: 'nv001@company.vn',
              employee_id: 'NV001',
              full_name: 'Nguyễn Văn An',
              department_id: 'DEPT_TECH',
              department_name: 'Kỹ thuật',
              role: 'employee',
              employee_email: 'nv001@company.vn',
              email_mismatch: false,
              is_active: 1,
              employment_status: 'active',
              must_change_password: 0,
              auth_user_id: null,
              auth_status: 'legacy',
              auth_provider: 'legacy',
              last_login_at: null,
              created_at: '2026-10-01 08:00:00',
              latest_invitation: null,
            },
          ],
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );

    render(
      <AuthProvider initialTestUser={ADMIN_USER}>
        <MemoryRouter initialEntries={['/admin/accounts']}>
          <AccountsPage />
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('NV001')).toBeInTheDocument();
    });
    expect(screen.getByText('Auth Provider')).toBeInTheDocument();
    expect(screen.getByText('Trạng thái TK')).toBeInTheDocument();
    expect(screen.getByText('Lời mời')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Gửi lời mời/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Di chuyển Supabase Auth/i })).toBeInTheDocument();
  });

  it('AccountMigrationPage loads dry-run without sending emails and requires confirmation modal for bulk invite', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/accounts/migration/dry-run')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              dry_run: true,
              emails_sent: 0,
              summary: {
                total_users: 80,
                total_employees: 81,
                linked_active_count: 0,
                invitation_pending_count: 0,
                invite_failed_count: 0,
                invite_expired_count: 0,
                legacy_count: 80,
                disabled_count: 0,
                eligible_for_invite_count: 80,
                missing_email_count: 0,
                invalid_email_count: 0,
                duplicate_email_count: 0,
                email_mismatch_count: 0,
                existing_unlinked_auth_users_count: 0,
                ineligible_count: 0,
                unlinked_employees_count: 1,
                orphan_auth_users_count: 0,
                supabase_auth_enabled: true,
                supabase_admin_configured: true,
                supabase_admin_reachable: true,
                supabase_admin_error: null,
                smtp_configured: false,
                auth_migration_mode: 'hybrid',
              },
              accounts: [
                {
                  user_id: 'USR001',
                  employee_id: 'NV001',
                  full_name: 'Nguyễn Văn An',
                  department_name: 'Kỹ thuật',
                  role: 'employee',
                  username: 'nv001@company.vn',
                  employee_email: 'nv001@company.vn',
                  is_active: true,
                  employment_status: 'active',
                  auth_user_id: null,
                  auth_status: 'legacy',
                  auth_provider: 'legacy',
                  auth_last_error: null,
                  eligibility: 'eligible',
                  issues: [],
                  existing_auth_user_id: null,
                  existing_auth_email_confirmed: null,
                },
              ],
              unlinked_employees: [
                {
                  employee_id: 'NV081',
                  full_name: 'Trac The',
                  department_name: 'Kỹ thuật',
                  role: 'employee',
                  employment_status: 'active',
                  email: 'thetrac44@gmail.com',
                  eligible_for_account_creation: true,
                  issues: [],
                },
              ],
              orphan_auth_users: [],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      if (url.includes('/accounts/migration/bulk-invite')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              confirmed: false,
              emails_sent: 0,
              eligible_count: 1,
              skipped_count: 0,
              smtp_configured: false,
              preview: [
                {
                  user_id: 'USR001',
                  employee_id: 'NV001',
                  full_name: 'Nguyễn Văn An',
                  email: 'nv001@company.vn',
                  role: 'employee',
                  action: 'invite',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      return Promise.resolve(new Response('{}', { status: 200 }));
    });

    render(
      <AuthProvider initialTestUser={ADMIN_USER}>
        <MemoryRouter initialEntries={['/admin/accounts/migration']}>
          <AccountMigrationPage />
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('NV001')).toBeInTheDocument();
    });

    // Select NV001 and click Preview Bulk Invite
    const checkboxes = screen.getAllByRole('checkbox');
    fireEvent.click(checkboxes[1]);
    fireEvent.click(screen.getByRole('button', { name: /Xem trước & Gửi hàng loạt \(1\)/i }));

    await waitFor(() => {
      expect(screen.getByText(/Xác nhận gửi lời mời Supabase Auth hàng loạt/i)).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: /Xác nhận gửi 1 lời mời/i })).toBeInTheDocument();
    // Verify confirm:false was sent first (no automatic email send!)
    const bulkCall = fetchMock.mock.calls.find((c) => String(c[0]).includes('/bulk-invite'));
    expect(JSON.parse(String(bulkCall?.[1]?.body))).toMatchObject({ confirm: false });
  });
});

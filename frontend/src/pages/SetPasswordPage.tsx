import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  Check,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Lock,
  ShieldCheck,
} from 'lucide-react';
import { ApiError, apiFetch, getStoredToken, setStoredToken } from '../lib/api';
import { getSupabaseClient, validateStrongPassword } from '../lib/supabase';
import { AuthUser, useAuth } from '../context/AuthContext';
import { getDefaultHomePath } from '../config/navigation';

interface InvitationSessionResp {
  user_id: string;
  employee_id: string;
  full_name: string;
  email: string;
  role: string;
  auth_status: string;
  already_active: boolean;
}

export const SetPasswordPage: React.FC = () => {
  const navigate = useNavigate();
  const { user, applyAuthenticatedUser, refreshProfile, showToast } = useAuth();

  const isLegacyForcedChange = Boolean(
    user && user.must_change_password && user.auth_provider !== 'supabase'
  );

  const [checkingSession, setCheckingSession] = useState<boolean>(!isLegacyForcedChange);
  const [invInfo, setInvInfo] = useState<InvitationSessionResp | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);

  const [currentPassword, setCurrentPassword] = useState<string>('');
  const [password, setPassword] = useState<string>('');
  const [confirmPassword, setConfirmPassword] = useState<string>('');
  const [showPwd, setShowPwd] = useState<boolean>(false);
  const [showConfirm, setShowConfirm] = useState<boolean>(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);

  useEffect(() => {
    if (isLegacyForcedChange) {
      setCheckingSession(false);
      return;
    }
    let active = true;
    const check = async () => {
      setCheckingSession(true);
      setSessionError(null);
      try {
        let token = getStoredToken();
        const sb = getSupabaseClient();
        if (sb) {
          const { data } = await sb.auth.getSession();
          if (data?.session?.access_token) {
            token = data.session.access_token;
            setStoredToken(token);
          }
        }
        if (!token) {
          throw new Error(
            'Phiên kích hoạt không tồn tại hoặc đã hết hạn. Vui lòng mở lại liên kết trong email mời kích hoạt tài khoản.'
          );
        }
        const resp = await apiFetch<InvitationSessionResp>('/auth/invitation-session', {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!active) return;
        setInvInfo(resp);
      } catch (err) {
        if (!active) return;
        setSessionError(
          err instanceof ApiError
            ? err.message
            : err instanceof Error
              ? err.message
              : 'Không thể xác minh phiên thiết lập mật khẩu.'
        );
      } finally {
        if (active) setCheckingSession(false);
      }
    };
    check();
    return () => {
      active = false;
    };
  }, [isLegacyForcedChange]);

  const policy = validateStrongPassword(password);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!policy.valid) {
      setFormError(policy.message || 'Mật khẩu chưa đạt yêu cầu bảo mật.');
      return;
    }
    if (password !== confirmPassword) {
      setFormError('Mật khẩu xác nhận không khớp với mật khẩu mới.');
      return;
    }

    setSubmitting(true);
    try {
      if (isLegacyForcedChange) {
        if (!currentPassword) {
          setFormError('Vui lòng nhập mật khẩu hiện tại.');
          setSubmitting(false);
          return;
        }
        await apiFetch('/auth/change-password', {
          method: 'POST',
          body: JSON.stringify({
            current_password: currentPassword,
            new_password: password,
          }),
        });
        const refreshed = await refreshProfile();
        showToast('Đổi mật khẩu thành công!', 'success');
        navigate(refreshed ? getDefaultHomePath(refreshed) : '/dashboard', { replace: true });
        return;
      }

      const sb = getSupabaseClient();
      if (!sb) {
        throw new Error('Supabase Auth chưa được cấu hình trên trình duyệt. Vui lòng liên hệ Quản trị hệ thống.');
      }

      // 1. Update password directly in Supabase Auth (NEVER stored in public.users)
      const { error: updateErr } = await sb.auth.updateUser({ password });
      if (updateErr) {
        throw new Error(updateErr.message || 'Không thể cập nhật mật khẩu trên Supabase Auth.');
      }

      // 2. Refresh access token and call backend /api/auth/complete-invitation
      const { data: sessionData } = await sb.auth.getSession();
      const activeToken = sessionData?.session?.access_token || getStoredToken();
      if (!activeToken) {
        throw new Error('Không thể lấy phiên đăng nhập sau khi thiết lập mật khẩu.');
      }
      setStoredToken(activeToken);

      const completion = await apiFetch<{
        status: string;
        message: string;
        user: AuthUser;
      }>('/auth/complete-invitation', {
        method: 'POST',
        headers: { Authorization: `Bearer ${activeToken}` },
      });

      applyAuthenticatedUser(completion.user, activeToken);
      showToast('Thiết lập mật khẩu và kích hoạt tài khoản thành công!', 'success');
      navigate(getDefaultHomePath(completion.user), { replace: true });
    } catch (err) {
      setFormError(
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : 'Thiết lập mật khẩu thất bại. Vui lòng thử lại.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-brand-bg flex items-center justify-center p-4">
      <div className="w-full max-w-md rounded-card border border-brand-border bg-white p-6 sm:p-7 shadow-card">
        <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-brand-blue mb-1.5">
          <ShieldCheck className="w-3.5 h-3.5" />
          HR Attendance Copilot • Thiết lập bảo mật
        </div>

        {checkingSession ? (
          <div className="py-10 text-center space-y-3">
            <Loader2 className="w-8 h-8 text-brand-blue animate-spin mx-auto" />
            <p className="text-xs text-slate-600">Đang kiểm tra phiên kích hoạt...</p>
          </div>
        ) : sessionError ? (
          <div className="space-y-4 py-2">
            <h1 className="text-lg font-bold text-slate-900">Phiên kích hoạt không hợp lệ</h1>
            <div
              role="alert"
              className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 flex items-start gap-2 text-xs text-brand-red"
            >
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{sessionError}</span>
            </div>
            <Link
              to="/login"
              className="inline-flex items-center justify-center w-full py-2.5 px-4 rounded-xl bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700"
            >
              Quay về trang Đăng nhập
            </Link>
          </div>
        ) : (
          <>
            <div className="mb-4">
              <h1 className="text-xl font-bold text-slate-900">
                {isLegacyForcedChange ? 'Đổi mật khẩu bắt buộc lần đầu' : 'Thiết lập mật khẩu lần đầu'}
              </h1>
              <p className="mt-1 text-xs text-slate-500 leading-relaxed">
                {isLegacyForcedChange
                  ? `Tài khoản ${user?.username} yêu cầu đổi mật khẩu trước khi truy cập hệ thống.`
                  : invInfo
                    ? `Hoàn tất kích hoạt tài khoản cho ${invInfo.full_name} (${invInfo.email}).`
                    : 'Tạo mật khẩu bảo mật cho tài khoản đăng nhập của bạn.'}
              </p>
            </div>

            {formError && (
              <div
                role="alert"
                className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 flex items-start gap-2 text-xs text-brand-red"
              >
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{formError}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} noValidate className="space-y-3.5">
              {isLegacyForcedChange && (
                <div>
                  <label htmlFor="set-current-password" className="block text-xs font-semibold text-slate-700 mb-1">
                    Mật khẩu hiện tại *
                  </label>
                  <div className="relative">
                    <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                    <input
                      id="set-current-password"
                      type="password"
                      required
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                      className="w-full pl-10 pr-3 py-2.5 text-sm rounded-xl border border-slate-300 focus:outline-none focus:border-brand-blue"
                    />
                  </div>
                </div>
              )}

              <div>
                <label htmlFor="set-new-password" className="block text-xs font-semibold text-slate-700 mb-1">
                  Mật khẩu mới *
                </label>
                <div className="relative">
                  <KeyRound className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    id="set-new-password"
                    type={showPwd ? 'text' : 'password'}
                    autoComplete="new-password"
                    required
                    disabled={submitting}
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      if (formError) setFormError(null);
                    }}
                    placeholder="Tối thiểu 8 ký tự, gồm chữ hoa, thường và số"
                    className="w-full pl-10 pr-11 py-2.5 text-sm rounded-xl border border-slate-300 focus:outline-none focus:border-brand-blue"
                  />
                  <button
                    type="button"
                    aria-label={showPwd ? 'Ẩn mật khẩu mới' : 'Hiện mật khẩu mới'}
                    onClick={() => setShowPwd((v) => !v)}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1.5 text-slate-400 hover:text-slate-700"
                  >
                    {showPwd ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              <div>
                <label htmlFor="set-confirm-password" className="block text-xs font-semibold text-slate-700 mb-1">
                  Xác nhận mật khẩu mới *
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    id="set-confirm-password"
                    type={showConfirm ? 'text' : 'password'}
                    autoComplete="new-password"
                    required
                    disabled={submitting}
                    value={confirmPassword}
                    onChange={(e) => {
                      setConfirmPassword(e.target.value);
                      if (formError) setFormError(null);
                    }}
                    placeholder="Nhập lại mật khẩu mới"
                    className="w-full pl-10 pr-11 py-2.5 text-sm rounded-xl border border-slate-300 focus:outline-none focus:border-brand-blue"
                  />
                  <button
                    type="button"
                    aria-label={showConfirm ? 'Ẩn mật khẩu xác nhận' : 'Hiện mật khẩu xác nhận'}
                    onClick={() => setShowConfirm((v) => !v)}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1.5 text-slate-400 hover:text-slate-700"
                  >
                    {showConfirm ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              {/* Password Strength Checklist */}
              <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 space-y-1 text-[11px]">
                <p className="font-semibold text-slate-700 mb-1">Yêu cầu mật khẩu an toàn:</p>
                {[
                  { ok: policy.checks.minLength, label: 'Tối thiểu 8 ký tự' },
                  { ok: policy.checks.hasUpper, label: 'Ít nhất 1 chữ cái in hoa (A-Z)' },
                  { ok: policy.checks.hasLower, label: 'Ít nhất 1 chữ cái in thường (a-z)' },
                  { ok: policy.checks.hasNumber, label: 'Ít nhất 1 chữ số (0-9)' },
                ].map((rule) => (
                  <div
                    key={rule.label}
                    className={`flex items-center gap-1.5 ${rule.ok ? 'text-brand-green font-medium' : 'text-slate-500'}`}
                  >
                    <Check className={`w-3.5 h-3.5 ${rule.ok ? 'opacity-100' : 'opacity-30'}`} />
                    <span>{rule.label}</span>
                  </div>
                ))}
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="w-full inline-flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-brand-blue text-white text-sm font-semibold hover:bg-blue-700 disabled:opacity-60 transition-colors"
              >
                {submitting ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
                    <span>Đang kích hoạt tài khoản...</span>
                  </>
                ) : (
                  <span>Hoàn tất thiết lập mật khẩu</span>
                )}
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
};

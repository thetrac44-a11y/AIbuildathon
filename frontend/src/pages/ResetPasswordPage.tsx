import React, { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Lock,
  ShieldCheck,
} from 'lucide-react';
import { apiFetch, setStoredToken } from '../lib/api';
import {
  getSupabaseClient,
  initSupabaseClientFromConfig,
  parseAuthCallbackUrl,
  PublicAuthConfig,
  validateStrongPassword,
} from '../lib/supabase';

export const ResetPasswordPage: React.FC = () => {
  const location = useLocation();
  const initialParsedRef = useRef(parseAuthCallbackUrl(location.search, location.hash));
  const startedRef = useRef(false);

  const [checking, setChecking] = useState(true);
  const [hasRecoverySession, setHasRecoverySession] = useState(false);
  const [sessionError, setSessionError] = useState<string | null>(null);

  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPwd, setShowPwd] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;

    const init = async () => {
      setChecking(true);
      setSessionError(null);
      const parsed = initialParsedRef.current;

      if (parsed.error || parsed.errorCode) {
        if (typeof window !== 'undefined' && (window.location.hash || window.location.search)) {
          try {
            window.history.replaceState({}, document.title, location.pathname);
          } catch {
            // ignore
          }
        }
        setSessionError(
          'Liên kết đặt lại mật khẩu đã hết hạn hoặc không hợp lệ. Vui lòng yêu cầu một liên kết mới.'
        );
        setChecking(false);
        return;
      }

      let sb = getSupabaseClient();
      if (!sb) {
        try {
          const cfg = await apiFetch<PublicAuthConfig>('/auth/config');
          sb = initSupabaseClientFromConfig(cfg);
        } catch {
          // handled below
        }
      }
      if (!sb) {
        setSessionError('Frontend chưa cấu hình Supabase Auth để xử lý đặt lại mật khẩu.');
        setChecking(false);
        return;
      }

      try {
        if (parsed.accessToken && parsed.refreshToken) {
          const { error } = await sb.auth.setSession({
            access_token: parsed.accessToken,
            refresh_token: parsed.refreshToken,
          });
          if (error) throw error;
        } else if (parsed.tokenHash) {
          const { error } = await sb.auth.verifyOtp({
            token_hash: parsed.tokenHash,
            type: 'recovery',
          });
          if (error) throw error;
        } else if (parsed.code) {
          const { error } = await sb.auth.exchangeCodeForSession(parsed.code);
          if (error) throw error;
        }

        if (typeof window !== 'undefined' && (window.location.hash || window.location.search)) {
          try {
            window.history.replaceState({}, document.title, location.pathname);
          } catch {
            // ignore
          }
        }

        const { data } = await sb.auth.getSession();
        if (!data?.session?.access_token) {
          throw new Error(
            'Không tìm thấy phiên đặt lại mật khẩu hợp lệ. Liên kết có thể đã hết hạn hoặc đã được sử dụng.'
          );
        }
        setHasRecoverySession(true);
      } catch (err) {
        setSessionError(
          err instanceof Error
            ? err.message
            : 'Liên kết đặt lại mật khẩu đã hết hạn hoặc không hợp lệ.'
        );
      } finally {
        setChecking(false);
      }
    };
    init();
  }, [location.pathname]);

  const policy = validateStrongPassword(password);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    if (!policy.valid) {
      setFormError(policy.message || 'Mật khẩu mới chưa đạt tiêu chuẩn bảo mật.');
      return;
    }
    if (password !== confirmPassword) {
      setFormError('Mật khẩu xác nhận không khớp.');
      return;
    }

    const sb = getSupabaseClient();
    if (!sb) {
      setFormError('Supabase Auth chưa được cấu hình trên trình duyệt.');
      return;
    }

    setSubmitting(true);
    try {
      const { error } = await sb.auth.updateUser({ password });
      if (error) {
        throw new Error(error.message || 'Không thể đặt lại mật khẩu mới.');
      }

      // If this account was still awaiting first-time activation after email confirmation, finalize it cleanly
      const { data: sessionData } = await sb.auth.getSession();
      const activeToken = sessionData?.session?.access_token;
      if (activeToken) {
        await apiFetch('/auth/complete-invitation', {
          method: 'POST',
          headers: { Authorization: `Bearer ${activeToken}` },
        }).catch(() => {});
      }

      await sb.auth.signOut().catch(() => {});
      setStoredToken(null);
      setDone(true);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Đặt lại mật khẩu thất bại.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-brand-bg flex items-center justify-center p-4">
      <div className="w-full max-w-md rounded-card border border-brand-border bg-white p-6 sm:p-7 shadow-card">
        <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-brand-blue mb-1.5">
          <ShieldCheck className="w-3.5 h-3.5" />
          HR Attendance Copilot • Đặt lại mật khẩu
        </div>

        {checking ? (
          <div className="py-10 text-center space-y-3">
            <Loader2 className="w-8 h-8 text-brand-blue animate-spin mx-auto" />
            <p className="text-xs text-slate-600">Đang xác minh liên kết đặt lại mật khẩu...</p>
          </div>
        ) : done ? (
          <div className="space-y-4 py-2">
            <div className="flex items-center gap-2 text-brand-green">
              <CheckCircle2 className="w-6 h-6" />
              <h1 className="text-lg font-bold text-slate-900">Đặt lại mật khẩu thành công</h1>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              Mật khẩu của bạn đã được cập nhật và kích hoạt trên Supabase Auth. Vui lòng đăng nhập lại bằng mật khẩu mới.
            </p>
            <Link
              to="/login"
              className="w-full inline-flex items-center justify-center py-2.5 px-4 rounded-xl bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700"
            >
              Đi tới trang Đăng nhập
            </Link>
          </div>
        ) : !hasRecoverySession || sessionError ? (
          <div className="space-y-4 py-2">
            <h1 className="text-lg font-bold text-slate-900">Liên kết đặt lại mật khẩu hết hạn</h1>
            <div
              role="alert"
              className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 flex items-start gap-2 text-xs text-brand-red"
            >
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{sessionError}</span>
            </div>
            <div className="flex gap-2.5">
              <Link
                to="/forgot-password"
                className="flex-1 inline-flex items-center justify-center py-2.5 px-4 rounded-xl bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700"
              >
                Gửi lại liên kết
              </Link>
              <Link
                to="/login"
                className="flex-1 inline-flex items-center justify-center py-2.5 px-4 rounded-xl border border-brand-border text-slate-700 text-xs font-semibold hover:bg-slate-50"
              >
                Đăng nhập
              </Link>
            </div>
          </div>
        ) : (
          <>
            <h1 className="text-xl font-bold text-slate-900">Tạo mật khẩu mới</h1>
            <p className="mt-1 text-xs text-slate-500">
              Nhập mật khẩu mới cho tài khoản của bạn. Mật khẩu cũ sẽ không còn hiệu lực.
            </p>

            {formError && (
              <div
                role="alert"
                className="mt-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 flex items-start gap-2 text-xs text-brand-red"
              >
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{formError}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} noValidate className="mt-4 space-y-3.5">
              <div>
                <label htmlFor="reset-new-password" className="block text-xs font-semibold text-slate-700 mb-1">
                  Mật khẩu mới *
                </label>
                <div className="relative">
                  <KeyRound className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    id="reset-new-password"
                    type={showPwd ? 'text' : 'password'}
                    autoComplete="new-password"
                    required
                    disabled={submitting}
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      if (formError) setFormError(null);
                    }}
                    placeholder="Tối thiểu 8 ký tự, chữ hoa, thường, số"
                    className="w-full pl-10 pr-11 py-2.5 text-sm rounded-xl border border-slate-300 focus:outline-none focus:border-brand-blue"
                  />
                  <button
                    type="button"
                    aria-label={showPwd ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'}
                    onClick={() => setShowPwd((v) => !v)}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1.5 text-slate-400 hover:text-slate-700"
                  >
                    {showPwd ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              <div>
                <label htmlFor="reset-confirm-password" className="block text-xs font-semibold text-slate-700 mb-1">
                  Nhập lại mật khẩu mới *
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    id="reset-confirm-password"
                    type={showPwd ? 'text' : 'password'}
                    autoComplete="new-password"
                    required
                    disabled={submitting}
                    value={confirmPassword}
                    onChange={(e) => {
                      setConfirmPassword(e.target.value);
                      if (formError) setFormError(null);
                    }}
                    placeholder="Xác nhận mật khẩu mới"
                    className="w-full pl-10 pr-3.5 py-2.5 text-sm rounded-xl border border-slate-300 focus:outline-none focus:border-brand-blue"
                  />
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 space-y-1 text-[11px]">
                {[
                  { ok: policy.checks.minLength, label: 'Tối thiểu 8 ký tự' },
                  { ok: policy.checks.hasUpper, label: 'Ít nhất 1 chữ in hoa (A-Z)' },
                  { ok: policy.checks.hasLower, label: 'Ít nhất 1 chữ in thường (a-z)' },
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
                className="w-full inline-flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-brand-blue text-white text-sm font-semibold hover:bg-blue-700 disabled:opacity-60"
              >
                {submitting ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
                    <span>Đang lưu mật khẩu mới...</span>
                  </>
                ) : (
                  <span>Cập nhật mật khẩu mới</span>
                )}
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
};

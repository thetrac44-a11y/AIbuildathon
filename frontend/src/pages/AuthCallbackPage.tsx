import React, { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { AlertCircle, CheckCircle2, Loader2, MailWarning, ShieldCheck } from 'lucide-react';
import { ApiError, apiFetch, setStoredToken } from '../lib/api';
import {
  getSupabaseClient,
  initSupabaseClientFromConfig,
  parseAuthCallbackUrl,
  PublicAuthConfig,
} from '../lib/supabase';
import { useAuth } from '../context/AuthContext';
import { getDefaultHomePath } from '../config/navigation';

type CallbackState = 'processing' | 'error' | 'success';

interface InvitationSessionResp {
  status: string;
  user_id: string;
  employee_id: string;
  full_name: string;
  email: string;
  role: string;
  auth_status: string;
  already_active: boolean;
}

export const AuthCallbackPage: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const { refreshProfile } = useAuth();

  // Capture URL tokens once on initial mount so StrictMode double-effect or history cleanup never loses them
  const initialParsedRef = useRef(parseAuthCallbackUrl(location.search, location.hash));
  const startedRef = useRef(false);

  const [state, setState] = useState<CallbackState>('processing');
  const [statusMessage, setStatusMessage] = useState<string>('Đang xác thực liên kết từ email...');
  const [errorDetail, setErrorDetail] = useState<string | null>(null);
  const [isRecoveryFlow, setIsRecoveryFlow] = useState<boolean>(
    initialParsedRef.current.type === 'recovery'
  );

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;

    const run = async () => {
      const parsed = initialParsedRef.current;
      if (parsed.type === 'recovery') {
        setIsRecoveryFlow(true);
      }

      if (parsed.error || parsed.errorCode) {
        const desc = (parsed.errorDescription || parsed.error || '').replace(/\+/g, ' ');
        const lower = `${parsed.error || ''} ${parsed.errorCode || ''} ${desc}`.toLowerCase();
        if (lower.includes('expired') || lower.includes('otp_expired')) {
          setErrorDetail(
            'Liên kết kích hoạt hoặc đặt lại mật khẩu đã hết hạn hoặc đã được sử dụng trước đó. Nếu email của bạn đã được xác nhận, hãy dùng nút "Quên mật khẩu" bên dưới để tạo mật khẩu mới; hoặc liên hệ HR/Admin gửi lại lời mời.'
          );
        } else if (lower.includes('access_denied') || lower.includes('invalid')) {
          setErrorDetail(
            'Liên kết xác thực không hợp lệ, đã được sử dụng trước đó hoặc đã bị thu hồi. Vui lòng dùng "Quên mật khẩu" hoặc liên hệ bộ phận Nhân sự (HR).'
          );
        } else {
          setErrorDetail(desc || 'Không thể xác thực liên kết email. Vui lòng thử lại hoặc liên hệ HR/Admin.');
        }
        if (typeof window !== 'undefined' && (window.location.hash || window.location.search)) {
          try {
            window.history.replaceState({}, document.title, location.pathname);
          } catch {
            // ignore
          }
        }
        setState('error');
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
        setErrorDetail(
          'Frontend chưa được cấu hình Supabase Auth (thiếu VITE_SUPABASE_URL hoặc VITE_SUPABASE_ANON_KEY). Vui lòng liên hệ Quản trị hệ thống.'
        );
        setState('error');
        return;
      }

      try {
        let accessToken: string | null = null;

        if (parsed.accessToken && parsed.refreshToken) {
          setStatusMessage('Đang thiết lập phiên xác thực an toàn...');
          const { data, error } = await sb.auth.setSession({
            access_token: parsed.accessToken,
            refresh_token: parsed.refreshToken,
          });
          if (error || !data.session?.access_token) {
            throw new Error(error?.message || 'Phiên xác thực từ liên kết không hợp lệ hoặc đã hết hạn.');
          }
          accessToken = data.session.access_token;
        } else if (parsed.tokenHash && parsed.type) {
          setStatusMessage('Đang xác minh mã OTP từ liên kết email...');
          const otpType = parsed.type as 'invite' | 'recovery' | 'signup' | 'email' | 'magiclink';
          const { data, error } = await sb.auth.verifyOtp({
            token_hash: parsed.tokenHash,
            type: otpType,
          });
          if (error || !data.session?.access_token) {
            throw new Error(error?.message || 'Mã xác thực trong liên kết đã hết hạn hoặc đã được sử dụng.');
          }
          accessToken = data.session.access_token;
        } else if (parsed.code) {
          setStatusMessage('Đang trao đổi mã phiên xác thực...');
          const { data, error } = await sb.auth.exchangeCodeForSession(parsed.code);
          if (error || !data.session?.access_token) {
            throw new Error(error?.message || 'Mã xác thực đã hết hạn hoặc không hợp lệ.');
          }
          accessToken = data.session.access_token;
        } else {
          const { data } = await sb.auth.getSession();
          accessToken = data.session?.access_token ?? null;
        }

        // Remove sensitive tokens from browser address bar once exchanged
        if (typeof window !== 'undefined' && (window.location.hash || window.location.search)) {
          try {
            window.history.replaceState({}, document.title, location.pathname);
          } catch {
            // ignore
          }
        }

        if (!accessToken) {
          throw new Error(
            'Không tìm thấy phiên xác thực hợp lệ trong liên kết. Liên kết có thể đã hết hạn, bị thu hồi hoặc đã được sử dụng.'
          );
        }

        setStoredToken(accessToken);

        if (parsed.type === 'recovery') {
          setState('success');
          setStatusMessage('Xác thực liên kết đặt lại mật khẩu thành công. Đang chuyển hướng...');
          navigate('/reset-password', { replace: true });
          return;
        }

        setStatusMessage('Đang kiểm tra liên kết hồ sơ nhân sự...');
        const invSession = await apiFetch<InvitationSessionResp>('/auth/invitation-session', {
          headers: { Authorization: `Bearer ${accessToken}` },
        });

        if (parsed.type === 'invite' || !invSession.already_active) {
          setState('success');
          setStatusMessage('Xác thực lời mời thành công. Đang chuyển tới bước thiết lập mật khẩu...');
          navigate('/accept-invitation', { replace: true });
          return;
        }

        const profile = await refreshProfile();
        setState('success');
        if (profile) {
          navigate(getDefaultHomePath(profile), { replace: true });
        } else {
          navigate('/login', { replace: true });
        }
      } catch (err) {
        const msg =
          err instanceof ApiError
            ? err.message
            : err instanceof Error
              ? err.message
              : 'Không thể xử lý liên kết xác thực. Vui lòng thử lại.';
        setErrorDetail(msg);
        setState('error');
      }
    };

    run();
  }, [location.pathname, navigate, refreshProfile]);

  return (
    <div className="min-h-screen bg-brand-bg flex items-center justify-center p-4">
      <div className="w-full max-w-md rounded-card border border-brand-border bg-white p-7 shadow-card text-center">
        <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-brand-blue mb-3">
          <ShieldCheck className="w-4 h-4" />
          HR Attendance Copilot • Xác thực tài khoản
        </div>

        {state === 'processing' && (
          <div className="py-4 space-y-3">
            <Loader2 className="w-10 h-10 text-brand-blue animate-spin mx-auto" />
            <h1 className="text-lg font-bold text-slate-900">Đang xác thực liên kết</h1>
            <p className="text-xs text-slate-600 leading-relaxed">{statusMessage}</p>
          </div>
        )}

        {state === 'success' && (
          <div className="py-4 space-y-3">
            <CheckCircle2 className="w-10 h-10 text-brand-green mx-auto" />
            <h1 className="text-lg font-bold text-slate-900">Xác thực thành công</h1>
            <p className="text-xs text-slate-600 leading-relaxed">{statusMessage}</p>
          </div>
        )}

        {state === 'error' && (
          <div className="py-2 space-y-4">
            <div className="w-12 h-12 rounded-full bg-red-50 text-brand-red flex items-center justify-center mx-auto">
              <MailWarning className="w-6 h-6" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">Liên kết không hợp lệ hoặc đã hết hạn</h1>
              <div
                role="alert"
                className="mt-3 rounded-xl border border-red-200 bg-red-50/80 px-3.5 py-3 text-left flex items-start gap-2 text-xs text-brand-red"
              >
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span className="leading-relaxed">{errorDetail}</span>
              </div>
            </div>

            <div className="flex flex-col sm:flex-row gap-2.5 pt-2">
              <Link
                to={isRecoveryFlow ? '/forgot-password' : '/login'}
                className="flex-1 inline-flex items-center justify-center px-4 py-2.5 rounded-xl bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700"
              >
                {isRecoveryFlow ? 'Yêu cầu đặt lại mật khẩu mới' : 'Quay về trang Đăng nhập'}
              </Link>
              {!isRecoveryFlow && (
                <Link
                  to="/forgot-password"
                  className="flex-1 inline-flex items-center justify-center px-4 py-2.5 rounded-xl border border-brand-border text-slate-700 text-xs font-semibold hover:bg-slate-50"
                >
                  Quên mật khẩu
                </Link>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

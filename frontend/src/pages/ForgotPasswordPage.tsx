import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, ArrowLeft, CheckCircle2, Loader2, Mail, Send, ShieldCheck } from 'lucide-react';
import { apiFetch } from '../lib/api';
import { getSupabaseClient, initSupabaseClientFromConfig } from '../lib/supabase';
import { useAuth } from '../context/AuthContext';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export const ForgotPasswordPage: React.FC = () => {
  const { authConfig } = useAuth();
  const [email, setEmail] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const cleaned = email.trim().toLowerCase();
    if (!cleaned || !EMAIL_RE.test(cleaned)) {
      setError('Vui lòng nhập địa chỉ email doanh nghiệp hợp lệ.');
      return;
    }

    setSubmitting(true);
    try {
      const sb = getSupabaseClient() || initSupabaseClientFromConfig(authConfig);
      const redirectTo =
        authConfig?.reset_password_redirect_url ||
        (typeof window !== 'undefined' ? `${window.location.origin}/reset-password` : '/reset-password');

      if (sb) {
        const { error: sbError } = await sb.auth.resetPasswordForEmail(cleaned, { redirectTo });
        if (
          sbError &&
          (sbError.status === 429 ||
            /rate.?limit|too many|over_email_send/i.test(sbError.message || ''))
        ) {
          setError(
            'Dịch vụ gửi email Supabase đang tạm chạm giới hạn tốc độ (429 Email Rate Limit). Vui lòng cấu hình Custom SMTP trên Supabase Dashboard hoặc thử lại sau khi hết khung giới hạn.'
          );
          return;
        }
      } else {
        await apiFetch('/auth/forgot-password', {
          method: 'POST',
          body: JSON.stringify({ email: cleaned }),
        }).catch(() => {});
      }
      setSubmitted(true);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-brand-bg flex flex-col items-center justify-center p-4">
      <div className="w-full max-w-md rounded-card border border-brand-border bg-white p-6 sm:p-7 shadow-card">
        <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-brand-blue mb-1.5">
          <ShieldCheck className="w-3.5 h-3.5" />
          HR Attendance Copilot • Khôi phục mật khẩu
        </div>

        <h1 className="text-xl font-bold tracking-tight text-slate-900">Quên mật khẩu?</h1>
        <p className="mt-1 text-xs text-slate-500 leading-relaxed">
          Nhập email doanh nghiệp đã đăng ký. Hệ thống sẽ gửi liên kết đặt lại mật khẩu an toàn qua Supabase Auth.
        </p>

        {submitted ? (
          <div className="mt-5 space-y-4">
            <div
              role="status"
              className="rounded-control border border-emerald-200 bg-emerald-50/80 px-4 py-3.5 flex items-start gap-2.5 text-xs text-emerald-900"
            >
              <CheckCircle2 className="w-4 h-4 text-brand-green shrink-0 mt-0.5" />
              <div className="leading-relaxed">
                <p className="font-semibold">Đã tiếp nhận yêu cầu đặt lại mật khẩu</p>
                <p className="mt-1">
                  Nếu email hợp lệ và đã được đăng ký trong hệ thống, hướng dẫn đặt lại mật khẩu đã được gửi tới hộp thư của bạn. Vui lòng kiểm tra cả thư mục Spam/Quảng cáo.
                </p>
              </div>
            </div>
            <Link
              to="/login"
              className="w-full inline-flex items-center justify-center gap-1.5 py-2.5 px-4 rounded-control bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700 transition-colors"
            >
              <ArrowLeft className="w-4 h-4" />
              Quay về trang Đăng nhập
            </Link>
          </div>
        ) : (
          <form onSubmit={handleSubmit} noValidate className="mt-5 space-y-4">
            {error && (
              <div
                role="alert"
                className="rounded-control border border-red-200 bg-red-50 px-3 py-2.5 flex items-start gap-2 text-xs text-brand-red"
              >
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{error}</span>
              </div>
            )}

            <div>
              <label htmlFor="forgot-email" className="block text-xs font-semibold text-slate-700 mb-1">
                Email doanh nghiệp *
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  id="forgot-email"
                  type="email"
                  autoComplete="email"
                  required
                  disabled={submitting}
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (error) setError(null);
                  }}
                  placeholder="name@company.vn"
                  className="w-full pl-10 pr-3.5 py-2.5 text-sm rounded-control border border-brand-border-strong bg-white text-slate-900 focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full inline-flex items-center justify-center gap-2 py-2.5 px-4 rounded-control bg-brand-blue text-white text-sm font-semibold hover:bg-blue-700 disabled:opacity-60 transition-colors"
            >
              {submitting ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>Đang gửi yêu cầu...</span>
                </>
              ) : (
                <>
                  <Send className="w-4 h-4" />
                  <span>Gửi liên kết đặt lại mật khẩu</span>
                </>
              )}
            </button>

            <div className="text-center pt-1">
              <Link
                to="/login"
                className="inline-flex items-center gap-1 text-xs font-semibold text-slate-600 hover:text-brand-blue"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                Quay lại Đăng nhập
              </Link>
            </div>
          </form>
        )}
      </div>
    </div>
  );
};

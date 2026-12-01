import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  Building2,
  CheckCircle2,
  Loader2,
  Mail,
  ShieldCheck,
  UserCheck,
} from 'lucide-react';
import { ApiError, apiFetch, getStoredToken, setStoredToken } from '../lib/api';
import { getSupabaseClient } from '../lib/supabase';

interface InvitationSessionData {
  user_id: string;
  employee_id: string;
  full_name: string;
  email: string;
  department_name: string;
  position: string;
  role: string;
  auth_status: string;
  already_active: boolean;
}

const ROLE_LABELS: Record<string, string> = {
  employee: 'Nhân viên',
  manager: 'Trưởng phòng',
  hr: 'Nhân sự (HR)',
  executive: 'Cấp lãnh đạo',
  admin: 'Quản trị hệ thống',
};

export const AcceptInvitationPage: React.FC = () => {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [sessionInfo, setSessionInfo] = useState<InvitationSessionData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const verify = async () => {
      setLoading(true);
      setError(null);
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
            'Không tìm thấy phiên lời mời kích hoạt. Vui lòng mở trực tiếp liên kết từ email kích hoạt tài khoản hoặc liên hệ HR để gửi lại lời mời.'
          );
        }

        const data = await apiFetch<InvitationSessionData>('/auth/invitation-session', {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!active) return;
        setSessionInfo(data);
      } catch (err) {
        if (!active) return;
        setError(
          err instanceof ApiError
            ? err.message
            : err instanceof Error
              ? err.message
              : 'Liên kết kích hoạt không hợp lệ hoặc đã hết hạn.'
        );
      } finally {
        if (active) setLoading(false);
      }
    };
    verify();
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="min-h-screen bg-brand-bg flex items-center justify-center p-4">
      <div className="w-full max-w-lg rounded-card border border-brand-border bg-white p-6 sm:p-8 shadow-card">
        <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-brand-blue mb-2">
          <ShieldCheck className="w-4 h-4" />
          HR Attendance Copilot • Kích hoạt tài khoản nhân viên
        </div>

        {loading ? (
          <div className="py-10 text-center space-y-3">
            <Loader2 className="w-9 h-9 text-brand-blue animate-spin mx-auto" />
            <p className="text-xs text-slate-600">Đang xác minh lời mời kích hoạt tài khoản...</p>
          </div>
        ) : error || !sessionInfo ? (
          <div className="space-y-4 py-3">
            <h1 className="text-xl font-bold text-slate-900">Không thể xác nhận lời mời</h1>
            <div
              role="alert"
              className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 flex items-start gap-2.5 text-xs text-brand-red"
            >
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span className="leading-relaxed">{error}</span>
            </div>
            <p className="text-xs text-slate-500">
              Nếu email lời mời đã quá hạn hoặc đã bị thu hồi, hãy liên hệ bộ phận Nhân sự (HR) để gửi lại lời mời mới.
            </p>
            <div className="pt-2 flex gap-2.5">
              <Link
                to="/login"
                className="inline-flex items-center justify-center px-4 py-2.5 rounded-xl bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700"
              >
                Quay về trang Đăng nhập
              </Link>
              <Link
                to="/forgot-password"
                className="inline-flex items-center justify-center px-4 py-2.5 rounded-xl border border-brand-border text-slate-700 text-xs font-semibold hover:bg-slate-50"
              >
                Đặt lại mật khẩu
              </Link>
            </div>
          </div>
        ) : sessionInfo.already_active ? (
          <div className="space-y-4 py-2">
            <div className="flex items-center gap-2 text-brand-green">
              <CheckCircle2 className="w-6 h-6" />
              <h1 className="text-xl font-bold text-slate-900">Tài khoản đã được kích hoạt</h1>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              Tài khoản <strong>{sessionInfo.email}</strong> ({sessionInfo.full_name}) đã hoàn tất kích hoạt trước đó.
              Bạn có thể đăng nhập trực tiếp bằng email và mật khẩu đã thiết lập.
            </p>
            <div className="pt-2 flex gap-2.5">
              <button
                type="button"
                onClick={() => navigate('/login', { replace: true })}
                className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700"
              >
                Đi tới trang Đăng nhập
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-5">
            <div>
              <h1 className="text-xl font-bold text-slate-900">Chào mừng {sessionInfo.full_name}!</h1>
              <p className="mt-1 text-xs text-slate-600 leading-relaxed">
                Lời mời kích hoạt tài khoản của bạn đã được xác nhận. Vui lòng kiểm tra thông tin hồ sơ bên dưới và tiếp tục thiết lập mật khẩu đăng nhập riêng của bạn.
              </p>
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-4 space-y-2.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-500 flex items-center gap-1.5">
                  <UserCheck className="w-3.5 h-3.5 text-brand-blue" /> Mã nhân viên
                </span>
                <span className="font-mono font-semibold text-slate-900">{sessionInfo.employee_id}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-500 flex items-center gap-1.5">
                  <Mail className="w-3.5 h-3.5 text-brand-blue" /> Email đăng nhập
                </span>
                <span className="font-mono font-medium text-slate-900">{sessionInfo.email}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-500 flex items-center gap-1.5">
                  <Building2 className="w-3.5 h-3.5 text-brand-blue" /> Phòng ban / Chức danh
                </span>
                <span className="font-medium text-slate-900 text-right">
                  {sessionInfo.department_name} • {sessionInfo.position}
                </span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-500 flex items-center gap-1.5">
                  <ShieldCheck className="w-3.5 h-3.5 text-brand-blue" /> Nhóm quyền RBAC
                </span>
                <span className="font-semibold text-brand-navy">
                  {ROLE_LABELS[sessionInfo.role] || sessionInfo.role}
                </span>
              </div>
            </div>

            <button
              type="button"
              onClick={() => navigate('/set-password')}
              className="w-full inline-flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-brand-blue text-white text-sm font-semibold shadow-sm hover:bg-blue-700 transition-colors"
            >
              <span>Tiếp tục thiết lập mật khẩu lần đầu</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>
    </div>
  );
};

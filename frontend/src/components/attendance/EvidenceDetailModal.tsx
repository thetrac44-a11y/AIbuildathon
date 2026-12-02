import React, { useState } from 'react';
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  Clock,
  Lock,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { apiFetch, ApiError } from '../../lib/api';
import { StatusBadge, type BadgeVariant } from '../ui/StatusBadge';

export interface AttendanceEvidenceItem {
  evidence_id: number;
  attendance_id: number;
  employee_id: string;
  event_type: 'check_in' | 'check_out' | string;
  evidence_type: string;
  mime_type: string | null;
  file_size_bytes: number | null;
  trigger_reason: string;
  upload_status: 'available' | 'failed' | 'expired' | 'none' | string;
  raw_upload_status?: string;
  upload_error?: string | null;
  consent_verified: boolean;
  captured_at: string;
  expires_at: string;
  signed_url: string | null;
  signed_url_expires_at: string | null;
  signed_url_ttl_seconds: number | null;
  work_date?: string;
  check_in?: string | null;
  check_out?: string | null;
  employee_name?: string | null;
  department_name?: string | null;
}

const EVIDENCE_BADGE_MAP: Record<string, { label: string; variant: BadgeVariant }> = {
  available: { label: 'Có bằng chứng', variant: 'approved' },
  none: { label: 'Không có', variant: 'dismissed' },
  failed: { label: 'Lỗi lưu ảnh', variant: 'high' },
  expired: { label: 'Hết hạn / Đã xóa', variant: 'medium' },
};

export const EvidenceStatusBadge: React.FC<{ status?: string | null; count?: number }> = ({
  status,
  count,
}) => {
  const key = status || 'none';
  const cfg = EVIDENCE_BADGE_MAP[key] ?? EVIDENCE_BADGE_MAP.none;
  const label = key === 'available' && count && count > 1 ? `${cfg.label} (${count})` : cfg.label;
  return <StatusBadge label={label} variant={cfg.variant} />;
};

const EVENT_TYPE_VN: Record<string, string> = {
  check_in: 'Chấm công vào (Check-in)',
  check_out: 'Chấm công ra (Check-out)',
};

function formatFileSize(bytes: number | null | undefined): string {
  if (!bytes || bytes <= 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

interface EvidenceViewerSectionProps {
  evidence: AttendanceEvidenceItem[];
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  compact?: boolean;
}

export const EvidenceViewerSection: React.FC<EvidenceViewerSectionProps> = ({
  evidence,
  loading = false,
  error = null,
  onRetry,
  compact = false,
}) => {
  const [signedUrlOverrides, setSignedUrlOverrides] = useState<
    Record<number, { url: string; expiresAt: string }>
  >({});
  const [imgErrors, setImgErrors] = useState<Record<number, boolean>>({});
  const [refreshingId, setRefreshingId] = useState<number | null>(null);
  const [refreshError, setRefreshError] = useState<string | null>(null);

  const handleRefreshSignedUrl = async (evidenceId: number) => {
    setRefreshingId(evidenceId);
    setRefreshError(null);
    try {
      const res = await apiFetch<{
        evidence_id: number;
        signed_url: string;
        signed_url_expires_at: string;
      }>(`/attendance-evidence/${evidenceId}/signed-url`);
      setSignedUrlOverrides((prev) => ({
        ...prev,
        [evidenceId]: { url: res.signed_url, expiresAt: res.signed_url_expires_at },
      }));
      setImgErrors((prev) => ({ ...prev, [evidenceId]: false }));
    } catch (err) {
      setRefreshError(
        err instanceof ApiError ? err.message : 'Không thể cấp lại liên kết xem ảnh tạm thời.'
      );
    } finally {
      setRefreshingId(null);
    }
  };

  if (loading) {
    return (
      <div className="rounded-xl border border-brand-border bg-slate-50/70 p-4 text-xs text-slate-500">
        Đang tải thông tin bằng chứng chấm công...
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50/70 p-3.5 text-xs text-brand-red space-y-2">
        <div className="flex items-center gap-1.5 font-semibold">
          <XCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-red-200 bg-white text-[11px] font-semibold text-red-700 hover:bg-red-50"
          >
            <RefreshCw className="w-3 h-3" /> Thử lại
          </button>
        )}
      </div>
    );
  }

  if (!evidence || evidence.length === 0) {
    return (
      <div
        data-testid="evidence-empty-state"
        className="rounded-xl border border-dashed border-brand-border bg-slate-50/60 p-4 text-xs text-slate-500 flex items-start gap-2.5"
      >
        <Camera className="w-4 h-4 text-slate-400 shrink-0 mt-0.5" />
        <div>
          <p className="font-semibold text-slate-700">Không có ảnh bằng chứng lưu trữ</p>
          <p className="mt-0.5 text-[11px] text-slate-500 leading-relaxed">
            Theo chính sách bảo mật mặc định, chấm công bình thường không lưu ảnh khuôn mặt. Ảnh bằng
            chứng chỉ được chụp lưu khi phát sinh cảnh báo R1–R8 hoặc chấm công ngày nghỉ / ngoại lệ.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3" data-testid="evidence-list">
      {refreshError && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
          {refreshError}
        </div>
      )}

      {evidence.map((item) => {
        const override = signedUrlOverrides[item.evidence_id];
        const activeUrl = override?.url ?? item.signed_url;
        const activeExpiry = override?.expiresAt ?? item.signed_url_expires_at;
        const imgFailed = Boolean(imgErrors[item.evidence_id]);

        return (
          <div
            key={item.evidence_id}
            data-testid={`evidence-card-${item.evidence_id}`}
            className="rounded-xl border border-brand-border bg-white overflow-hidden shadow-sm"
          >
            <div className="px-3.5 py-2.5 bg-slate-50/80 border-b border-brand-border flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <Camera className="w-3.5 h-3.5 text-brand-blue shrink-0" />
                <span className="font-bold text-slate-800">
                  {EVENT_TYPE_VN[item.event_type] ?? item.event_type}
                </span>
                {item.work_date && (
                  <span className="font-mono text-[11px] text-slate-500">· {item.work_date}</span>
                )}
              </div>
              <EvidenceStatusBadge status={item.upload_status} />
            </div>

            <div className={`p-3.5 ${compact ? 'space-y-2.5' : 'space-y-3'}`}>
              {/* Image preview area via short-lived signed URL ONLY */}
              {item.upload_status === 'available' && activeUrl && !imgFailed ? (
                <div className="relative rounded-lg overflow-hidden border border-brand-border bg-slate-900 flex items-center justify-center max-h-64">
                  <img
                    src={activeUrl}
                    alt={`Ảnh bằng chứng ${item.event_type} nhân viên ${item.employee_id}`}
                    className="w-full max-h-64 object-contain"
                    onError={() =>
                      setImgErrors((prev) => ({ ...prev, [item.evidence_id]: true }))
                    }
                  />
                </div>
              ) : item.upload_status === 'available' ? (
                <div className="rounded-lg border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-900 flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5">
                    <AlertTriangle className="w-4 h-4 shrink-0 text-brand-amber" />
                    Liên kết ảnh tạm thời đã hết hạn hoặc không tải được.
                  </span>
                  <button
                    type="button"
                    disabled={refreshingId === item.evidence_id}
                    onClick={() => void handleRefreshSignedUrl(item.evidence_id)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-white border border-amber-300 text-[11px] font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`w-3 h-3 ${refreshingId === item.evidence_id ? 'animate-spin' : ''}`}
                    />
                    Tạo liên kết mới
                  </button>
                </div>
              ) : item.upload_status === 'failed' ? (
                <div className="rounded-lg border border-red-200 bg-red-50/70 p-3 text-xs text-brand-red flex items-start gap-2">
                  <XCircle className="w-4 h-4 shrink-0 mt-0.5" />
                  <div>
                    <p className="font-semibold">Tải ảnh bằng chứng thất bại (bản ghi chấm công vẫn được bảo toàn)</p>
                    {item.upload_error && (
                      <p className="mt-0.5 text-[11px] text-red-700/90">{item.upload_error}</p>
                    )}
                  </div>
                </div>
              ) : (
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600 flex items-start gap-2">
                  <Clock className="w-4 h-4 shrink-0 mt-0.5 text-slate-400" />
                  <div>
                    <p className="font-semibold text-slate-700">Bằng chứng đã hết hạn lưu trữ</p>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      Ảnh đã được xóa an toàn theo chính sách lưu trữ dữ liệu sinh trắc học. Lịch sử
                      chấm công gốc và kiểm toán vẫn được lưu giữ.
                    </p>
                  </div>
                </div>
              )}

              {/* Metadata grid (NO private storage path or permanent URL ever exposed!) */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px] text-slate-600">
                <div>
                  <span className="text-slate-400 block">Thời điểm chụp</span>
                  <span className="font-mono font-medium text-slate-800">{item.captured_at}</span>
                </div>
                <div>
                  <span className="text-slate-400 block">Lý do lưu bằng chứng</span>
                  <span className="font-medium text-slate-800">{item.trigger_reason}</span>
                </div>
                <div>
                  <span className="text-slate-400 block">Thời hạn lưu trữ đến</span>
                  <span className="font-mono text-slate-700">{item.expires_at}</span>
                </div>
                <div>
                  <span className="text-slate-400 block">Kích thước &amp; xác thực</span>
                  <span className="inline-flex items-center gap-1.5 font-medium text-slate-700">
                    {formatFileSize(item.file_size_bytes)}
                    {item.consent_verified && (
                      <span className="inline-flex items-center gap-0.5 text-brand-green">
                        <CheckCircle2 className="w-3 h-3" /> Có consent
                      </span>
                    )}
                  </span>
                </div>
              </div>

              {item.upload_status === 'available' && activeExpiry && (
                <div className="pt-2 border-t border-brand-border/70 flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-slate-500">
                  <span className="inline-flex items-center gap-1">
                    <Lock className="w-3 h-3 text-brand-teal" />
                    Liên kết bảo mật ngắn hạn · Đã ghi nhật ký truy cập
                  </span>
                  <button
                    type="button"
                    disabled={refreshingId === item.evidence_id}
                    onClick={() => void handleRefreshSignedUrl(item.evidence_id)}
                    className="inline-flex items-center gap-1 text-brand-blue font-semibold hover:underline disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`w-3 h-3 ${refreshingId === item.evidence_id ? 'animate-spin' : ''}`}
                    />
                    Làm mới liên kết
                  </button>
                </div>
              )}
            </div>
          </div>
        );
      })}

      <div className="rounded-lg border border-blue-100 bg-blue-50/50 px-3 py-2 flex items-start gap-2 text-[11px] text-slate-600">
        <ShieldCheck className="w-3.5 h-3.5 text-brand-blue shrink-0 mt-0.5" />
        <span>
          Ảnh bằng chứng được lưu riêng tư trong kho bảo mật, không dùng để huấn luyện AI và được tự
          động xóa sau thời hạn lưu trữ.
        </span>
      </div>
    </div>
  );
};

import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  Camera,
  History,
  MonitorSmartphone,
  Power,
  RefreshCw,
  ScanFace,
  ShieldAlert,
  Trash2,
  UserCheck,
  Users,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiFetch, ApiError } from '../lib/api';
import { ColumnDef, DataTable } from '../components/ui/DataTable';
import { KpiCard } from '../components/ui/KpiCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { ConfirmModal } from '../components/ui/ConfirmModal';
import { Card, PageHeader } from '../components/ui';
import { EnrollEmployeeTarget, FaceEnrollModal } from '../components/face/FaceEnrollModal';

interface FaceProfileRow {
  employee_id: string;
  full_name: string;
  department_id: string;
  department_name: string;
  position: string;
  employment_status: string;
  enrollment_status: 'not_enrolled' | 'enrolled' | 'needs_re_enrollment' | 'disabled';
  model_name: string | null;
  model_version: string | null;
  embedding_dimension: number | null;
  sample_count: number | null;
  enrolled_at: string | null;
  enrolled_by_name: string | null;
  is_active: boolean;
}

interface FaceProfilesResponse {
  summary: {
    total_employees: number;
    enrolled: number;
    not_enrolled: number;
    needs_re_enrollment: number;
    disabled: number;
  };
  total: number;
  items: FaceProfileRow[];
}

interface FaceScanLogRow {
  id: number;
  kiosk_device_id: string | null;
  device_name: string | null;
  employee_id: string | null;
  full_name: string | null;
  department_name: string | null;
  similarity_score: number | null;
  liveness_status: string;
  model_name: string;
  action: string;
  result: string;
  failure_code: string | null;
  message: string;
  created_at: string;
}

interface FaceLogsResponse {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  items: FaceScanLogRow[];
}

interface KioskOverviewRow {
  kiosk_device_id: string;
  device_name: string;
  location_name: string | null;
  branch_name: string | null;
  is_active: boolean;
  device_status: string;
  online: boolean;
  last_seen_at: string | null;
  activated_at: string | null;
}

interface FaceStatusResponse {
  engine: {
    ready: boolean;
    model_name: string;
    model_version: string;
    onnx_provider: string;
    embedding_dimension: number;
    liveness_implemented: boolean;
    liveness_note: string;
    error: string | null;
  };
  policy: {
    similarity_threshold: number;
    second_best_margin: number;
    auto_punch_enabled: boolean;
    checkin_window_start: string;
    checkin_window_end: string;
    checkout_earliest_time: string;
    scan_interval_ms: number;
  };
}

function renderEnrollStatus(statusVal: FaceProfileRow['enrollment_status']) {
  if (statusVal === 'enrolled') return <StatusBadge label="Đã đăng ký" variant="approved" />;
  if (statusVal === 'needs_re_enrollment') return <StatusBadge label="Cần đăng ký lại" variant="pending" />;
  if (statusVal === 'disabled') return <StatusBadge label="Đã vô hiệu hóa" variant="rejected" />;
  return <StatusBadge label="Chưa đăng ký" variant="dismissed" />;
}

function renderScanResult(result: string) {
  if (result === 'success') return <StatusBadge label="Thành công" variant="approved" />;
  if (result === 'duplicate') return <StatusBadge label="Trùng / Đã chấm" variant="info" />;
  if (result === 'blocked' || result === 'liveness_failed') return <StatusBadge label="Bị chặn" variant="pending" />;
  if (result === 'unrecognized' || result === 'ambiguous') return <StatusBadge label="Không khớp" variant="high" />;
  return <StatusBadge label="Từ chối ảnh" variant="dismissed" />;
}

export const FaceManagementPage: React.FC = () => {
  const { showToast } = useAuth();
  const [tab, setTab] = useState<'profiles' | 'logs' | 'kiosks'>('profiles');

  // Profiles state
  const [profilesResp, setProfilesResp] = useState<FaceProfilesResponse | null>(null);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [loadingProfiles, setLoadingProfiles] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Modals
  const [enrollTarget, setEnrollTarget] = useState<EnrollEmployeeTarget | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<FaceProfileRow | null>(null);

  // Logs state
  const [logsResp, setLogsResp] = useState<FaceLogsResponse | null>(null);
  const [logPage, setLogPage] = useState(1);
  const [logResultFilter, setLogResultFilter] = useState('all');
  const [logSearch, setLogSearch] = useState('');
  const [loadingLogs, setLoadingLogs] = useState(false);

  // Kiosk & Engine overview
  const [engineStatus, setEngineStatus] = useState<FaceStatusResponse | null>(null);
  const [kioskOverview, setKioskOverview] = useState<{ can_manage_devices: boolean; items: KioskOverviewRow[] }>({
    can_manage_devices: false,
    items: [],
  });

  const loadProfiles = useCallback(async () => {
    setLoadingProfiles(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ status: statusFilter });
      if (search.trim()) qs.set('search', search.trim());
      const [profData, stData, kioskData] = await Promise.all([
        apiFetch<FaceProfilesResponse>(`/face/profiles?${qs.toString()}`),
        apiFetch<FaceStatusResponse>('/face/status'),
        apiFetch<{ can_manage_devices: boolean; items: KioskOverviewRow[] }>('/face/kiosk-overview'),
      ]);
      setProfilesResp(profData);
      setEngineStatus(stData);
      setKioskOverview(kioskData);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải dữ liệu quản lý khuôn mặt.');
    } finally {
      setLoadingProfiles(false);
    }
  }, [search, statusFilter]);

  const loadLogs = useCallback(async () => {
    setLoadingLogs(true);
    try {
      const qs = new URLSearchParams({
        result: logResultFilter,
        page: String(logPage),
        page_size: '25',
      });
      if (logSearch.trim()) qs.set('search', logSearch.trim());
      const data = await apiFetch<FaceLogsResponse>(`/face/logs?${qs.toString()}`);
      setLogsResp(data);
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể tải lịch sử nhận diện.', 'error');
    } finally {
      setLoadingLogs(false);
    }
  }, [logPage, logResultFilter, logSearch, showToast]);

  useEffect(() => {
    void loadProfiles();
  }, [loadProfiles]);

  useEffect(() => {
    if (tab === 'logs') {
      void loadLogs();
    }
  }, [tab, loadLogs]);

  const handleToggleProfile = async (row: FaceProfileRow) => {
    try {
      await apiFetch(`/face/profiles/${row.employee_id}/status`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: !row.is_active }),
      });
      showToast(
        `Đã ${row.is_active ? 'vô hiệu hóa' : 'kích hoạt lại'} hồ sơ khuôn mặt của ${row.full_name}.`,
        'success'
      );
      void loadProfiles();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Cập nhật trạng thái hồ sơ thất bại.', 'error');
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await apiFetch(
        `/face/profiles/${deleteTarget.employee_id}?reason=${encodeURIComponent(
          'Xóa hồ sơ khuôn mặt theo yêu cầu / chính sách bảo mật từ HR Portal'
        )}`,
        { method: 'DELETE' }
      );
      showToast(`Đã xóa hồ sơ khuôn mặt của ${deleteTarget.full_name} (${deleteTarget.employee_id}).`, 'success');
      setDeleteTarget(null);
      void loadProfiles();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Xóa hồ sơ khuôn mặt thất bại.', 'error');
    }
  };

  const profileColumns: ColumnDef<FaceProfileRow>[] = [
    { key: 'employee_id', header: 'Mã NV', render: (r) => <span className="font-mono font-semibold">{r.employee_id}</span> },
    {
      key: 'full_name',
      header: 'Họ tên',
      render: (r) => (
        <div>
          <div className="font-semibold text-slate-900">{r.full_name}</div>
          <div className="text-[11px] text-slate-500">{r.position}</div>
        </div>
      ),
    },
    { key: 'department_name', header: 'Phòng ban' },
    { key: 'enrollment_status', header: 'Trạng thái khuôn mặt', render: (r) => renderEnrollStatus(r.enrollment_status) },
    {
      key: 'model_name',
      header: 'Model',
      render: (r) =>
        r.model_name ? (
          <span className="font-mono text-[11px] text-slate-700">
            {r.model_name} ({r.model_version || 'v1'} · {r.embedding_dimension || 512}d)
          </span>
        ) : (
          '—'
        ),
    },
    { key: 'enrolled_at', header: 'Ngày đăng ký', render: (r) => (r.enrolled_at ? r.enrolled_at.slice(0, 16) : '—') },
    { key: 'enrolled_by_name', header: 'Người đăng ký', render: (r) => r.enrolled_by_name || '—' },
    {
      key: 'actions',
      header: 'Thao tác',
      render: (r) => (
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            disabled={r.employment_status !== 'active'}
            onClick={() =>
              setEnrollTarget({
                employee_id: r.employee_id,
                full_name: r.full_name,
                department_name: r.department_name,
                enrollment_status: r.enrollment_status,
              })
            }
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-brand-blue text-white text-[11px] font-semibold hover:bg-blue-700 disabled:opacity-40"
          >
            <Camera className="w-3 h-3" />
            {r.enrollment_status === 'not_enrolled' ? 'Đăng ký' : 'Đăng ký lại'}
          </button>
          {r.enrollment_status !== 'not_enrolled' && (
            <>
              <button
                type="button"
                onClick={() => void handleToggleProfile(r)}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-brand-border text-[11px] font-medium hover:bg-slate-50"
              >
                <Power className="w-3 h-3" />
                {r.is_active ? 'Vô hiệu hóa' : 'Kích hoạt'}
              </button>
              <button
                type="button"
                onClick={() => setDeleteTarget(r)}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-rose-200 text-rose-700 text-[11px] font-medium hover:bg-rose-50"
              >
                <Trash2 className="w-3 h-3" /> Xóa
              </button>
            </>
          )}
        </div>
      ),
    },
  ];

  const logColumns: ColumnDef<FaceScanLogRow>[] = [
    { key: 'created_at', header: 'Thời điểm', render: (r) => <span className="font-mono text-[11px]">{String(r.created_at).slice(0, 19)}</span> },
    {
      key: 'kiosk_device_id',
      header: 'Thiết bị Kiosk',
      render: (r) => (
        <div>
          <div className="font-mono font-semibold text-brand-navy">{r.kiosk_device_id || '—'}</div>
          {r.device_name && <div className="text-[10px] text-slate-500">{r.device_name}</div>}
        </div>
      ),
    },
    {
      key: 'employee_id',
      header: 'Nhân viên',
      render: (r) =>
        r.employee_id ? (
          <div>
            <span className="font-mono font-semibold">{r.employee_id}</span> · {r.full_name || '—'}
          </div>
        ) : (
          <span className="text-slate-400">Chưa xác định</span>
        ),
    },
    {
      key: 'action',
      header: 'Hành động',
      render: (r) =>
        r.action === 'check_in' ? (
          <StatusBadge label="CHECK-IN" variant="approved" />
        ) : r.action === 'check_out' ? (
          <StatusBadge label="CHECK-OUT" variant="info" />
        ) : (
          <span className="text-slate-400">—</span>
        ),
    },
    { key: 'result', header: 'Kết quả', render: (r) => renderScanResult(r.result) },
    {
      key: 'similarity_score',
      header: 'Độ tương đồng',
      render: (r) => (r.similarity_score != null ? <span className="font-mono">{r.similarity_score.toFixed(4)}</span> : '—'),
    },
    {
      key: 'liveness_status',
      header: 'Liveness',
      render: (r) => (
        <span className="text-[11px] text-slate-500">
          {r.liveness_status === 'not_checked' ? 'Chưa bật' : r.liveness_status}
        </span>
      ),
    },
    { key: 'message', header: 'Chi tiết' },
  ];

  const summary = profilesResp?.summary;

  return (
    <div className="space-y-5">
      <PageHeader
        icon={<ScanFace className="w-5 h-5" />}
        title="Quản lý Khuôn mặt & Lịch sử Chấm công Kiosk"
        description="HR đăng ký hồ sơ khuôn mặt InsightFace (có xác nhận đồng ý), theo dõi lịch sử quét và đồng bộ máy chấm công Kiosk độc lập."
        actions={
          <div className="inline-flex flex-wrap items-center rounded-control border border-brand-border bg-slate-100/80 p-0.5">
            <button
              type="button"
              onClick={() => setTab('profiles')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                tab === 'profiles'
                  ? 'bg-white text-brand-navy shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <UserCheck className="w-3.5 h-3.5" /> Hồ sơ khuôn mặt
            </button>
            <button
              type="button"
              onClick={() => setTab('logs')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                tab === 'logs'
                  ? 'bg-white text-brand-navy shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <History className="w-3.5 h-3.5" /> Lịch sử nhận diện
            </button>
            <button
              type="button"
              onClick={() => setTab('kiosks')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                tab === 'kiosks'
                  ? 'bg-white text-brand-navy shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <MonitorSmartphone className="w-3.5 h-3.5" /> Trạng thái Kiosk &amp; Engine
            </button>
          </div>
        }
      />

      {/* KPIs */}
      {summary && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <KpiCard
            title="Tổng nhân sự"
            value={summary.total_employees}
            subtitle="Toàn công ty"
            icon={<Users className="w-4 h-4" />}
            tone="blue"
          />
          <KpiCard
            title="Đã đăng ký khuôn mặt"
            value={summary.enrolled}
            subtitle="InsightFace buffalo_l (512d)"
            icon={<UserCheck className="w-4 h-4" />}
            tone="green"
          />
          <KpiCard
            title="Chưa đăng ký"
            value={summary.not_enrolled}
            subtitle="Chưa có mẫu sinh trắc học"
            icon={<ScanFace className="w-4 h-4" />}
            tone="amber"
          />
          <KpiCard
            title="Cần ĐK lại / Vô hiệu hóa"
            value={`${summary.needs_re_enrollment} / ${summary.disabled}`}
            subtitle="Model cũ hoặc đã thu hồi"
            icon={<AlertTriangle className="w-4 h-4" />}
            tone="red"
          />
        </div>
      )}

      {/* Honest Liveness & Engine Warning */}
      {engineStatus && (
        <div className="rounded-card border border-amber-200 bg-amber-50/70 px-4 py-3 text-xs text-amber-900 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <ShieldAlert className="w-4 h-4 text-brand-amber shrink-0" />
            <span>
              <strong>InsightFace Engine ({engineStatus.engine.model_name}):</strong>{' '}
              {engineStatus.engine.ready
                ? 'Đang sẵn sàng trên CPU.'
                : engineStatus.engine.error || 'Chưa tải model.'}{' '}
              · <em>{engineStatus.engine.liveness_note}</em>
            </span>
          </div>
          <button
            type="button"
            onClick={() => void (tab === 'logs' ? loadLogs() : loadProfiles())}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-control bg-white border border-amber-200 text-amber-900 font-semibold hover:bg-amber-50 transition-colors"
          >
            <RefreshCw className="w-3 h-3" /> Làm mới
          </button>
        </div>
      )}

      {/* TAB A: FACE PROFILES */}
      {tab === 'profiles' && (
        <div className="space-y-4">
          <Card padding="sm" className="flex flex-wrap items-center gap-3 text-xs">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm mã NV, họ tên hoặc phòng ban..."
              className="flex-1 min-w-[220px] h-9 px-3 rounded-control border border-brand-border bg-white focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
            />
            <select
              aria-label="Lọc trạng thái đăng ký khuôn mặt"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="h-9 px-3 rounded-control border border-brand-border bg-white text-slate-700 focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
            >
              <option value="all">Tất cả trạng thái</option>
              <option value="enrolled">Đã đăng ký</option>
              <option value="not_enrolled">Chưa đăng ký</option>
              <option value="needs_re_enrollment">Cần đăng ký lại</option>
              <option value="disabled">Đã vô hiệu hóa</option>
            </select>
          </Card>

          {error && <ErrorState message={error} onRetry={() => void loadProfiles()} />}
          {loadingProfiles ? (
            <LoadingSkeleton rows={6} />
          ) : (
            <DataTable
              columns={profileColumns}
              data={profilesResp?.items ?? []}
              rowKey={(r) => r.employee_id}
              clientPageSize={20}
              emptyTitle="Không tìm thấy hồ sơ nhân viên phù hợp"
            />
          )}
        </div>
      )}

      {/* TAB B: FACE SCAN HISTORY */}
      {tab === 'logs' && (
        <div className="space-y-4">
          <Card padding="sm" className="flex flex-wrap items-center gap-3 text-xs">
            <input
              type="text"
              value={logSearch}
              onChange={(e) => {
                setLogSearch(e.target.value);
                setLogPage(1);
              }}
              placeholder="Tìm theo mã NV, tên nhân viên, mã thiết bị..."
              className="flex-1 min-w-[220px] h-9 px-3 rounded-control border border-brand-border bg-white focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
            />
            <select
              aria-label="Lọc kết quả quét"
              value={logResultFilter}
              onChange={(e) => {
                setLogResultFilter(e.target.value);
                setLogPage(1);
              }}
              className="h-9 px-3 rounded-control border border-brand-border bg-white text-slate-700 focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
            >
              <option value="all">Tất cả kết quả</option>
              <option value="success">Thành công</option>
              <option value="duplicate">Trùng / Đã chấm</option>
              <option value="blocked">Bị chặn chính sách</option>
              <option value="unrecognized">Không nhận diện được</option>
              <option value="ambiguous">Nhận diện mơ hồ</option>
              <option value="input_rejected">Ảnh không đạt</option>
            </select>
          </Card>

          {loadingLogs ? (
            <LoadingSkeleton rows={5} />
          ) : (
            <DataTable
              columns={logColumns}
              data={logsResp?.items ?? []}
              rowKey={(r) => String(r.id)}
              emptyTitle="Chưa có lượt quét khuôn mặt nào"
              pagination={
                logsResp
                  ? {
                      page: logsResp.page,
                      pageSize: logsResp.page_size,
                      totalCount: logsResp.total,
                      onPageChange: setLogPage,
                    }
                  : undefined
              }
            />
          )}
        </div>
      )}

      {/* TAB C: KIOSK & ENGINE OVERVIEW */}
      {tab === 'kiosks' && (
        <div className="space-y-4">
          <div className="rounded-card border border-brand-border bg-white p-5 shadow-sm space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Danh sách Máy chấm công Kiosk</h3>
                <p className="text-slate-500 mt-0.5">
                  Các máy Kiosk chạy trên website riêng (<code>kiosk-frontend</code>, cổng 5174 / subdomain riêng) và đồng bộ trực tiếp vào bảng Attendance.
                </p>
              </div>
              {kioskOverview.can_manage_devices && (
                <Link
                  to="/admin/kiosk"
                  className="px-3.5 py-2 rounded-lg bg-brand-blue text-white font-semibold hover:bg-blue-700"
                >
                  Mở quản trị Thiết bị &amp; Mã ghép nối →
                </Link>
              )}
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2">
              {kioskOverview.items.map((d) => (
                <div key={d.kiosk_device_id} className="rounded-xl border border-brand-border p-4 flex items-center justify-between gap-3">
                  <div>
                    <div className="font-mono font-bold text-brand-navy">{d.kiosk_device_id}</div>
                    <div className="font-semibold text-slate-900">{d.device_name}</div>
                    <div className="text-[11px] text-slate-500">
                      {d.location_name || '—'} · {d.branch_name || '—'}
                    </div>
                    <div className="text-[10px] text-slate-400 mt-1">
                      Hoạt động gần nhất: {d.last_seen_at ? String(d.last_seen_at).slice(0, 19) : 'Chưa kết nối'}
                    </div>
                  </div>
                  <div className="flex flex-col items-end gap-1.5">
                    <StatusBadge
                      label={d.online ? 'Online' : d.is_active ? 'Offline' : 'Vô hiệu hóa'}
                      variant={d.online ? 'approved' : d.is_active ? 'pending' : 'rejected'}
                    />
                    <span className="text-[10px] font-mono text-slate-500">{d.device_status}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {enrollTarget && (
        <FaceEnrollModal
          employee={enrollTarget}
          onClose={() => setEnrollTarget(null)}
          onSuccess={(msg) => {
            setEnrollTarget(null);
            showToast(msg, 'success');
            void loadProfiles();
          }}
        />
      )}

      <ConfirmModal
        isOpen={Boolean(deleteTarget)}
        title="Xác nhận xóa hồ sơ khuôn mặt"
        description={
          deleteTarget
            ? `Bạn có chắc muốn xóa vĩnh viễn vector khuôn mặt mã hóa của ${deleteTarget.full_name} (${deleteTarget.employee_id})? Hệ thống sẽ ghi nhận sự kiện rút đồng ý (withdrawn) và nhật ký kiểm toán.`
            : ''
        }
        confirmLabel="Xóa hồ sơ"
        cancelLabel="Hủy"
        isDanger
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void handleConfirmDelete()}
      />
    </div>
  );
};

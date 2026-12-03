import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, Camera, Eye, Lock, RefreshCw, X } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiFetch, ApiError } from '../lib/api';
import { formatPeriodLabel } from '../utils/periods';
import { AttendanceReviewTabs } from '../components/attendance/AttendanceReviewTabs';
import {
  type AttendanceEvidenceItem,
  EvidenceStatusBadge,
  EvidenceViewerSection,
} from '../components/attendance/EvidenceDetailModal';
import { FilterBar } from '../components/ui/FilterBar';
import { DataTable, type ColumnDef } from '../components/ui/DataTable';
import { StatusBadge } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { PageHeader } from '../components/ui/Card';
import { Button } from '../components/ui/Button';

const SOURCE_LABELS: Record<string, string> = {
  face_kiosk: 'Face Kiosk',
  excel_import: 'Excel / CSV',
  hr_adjusted: 'HR điều chỉnh (cũ)',
  manual: 'Thủ công',
  biometric: 'Sinh trắc học cũ',
  leave_system: 'Hệ thống nghỉ phép',
};

function formatAttendanceSource(src: string): string {
  return SOURCE_LABELS[src] || src;
}

interface AttendanceRow {
  id: number;
  employee_id: string;
  full_name: string;
  department_id: string;
  department_name: string;
  work_date: string;
  check_in: string | null;
  check_out: string | null;
  work_hours: number;
  late_minutes: number;
  is_late: number;
  unexcused?: boolean | number;
  status: string;
  source: string;
  evidence_status?: 'available' | 'none' | 'failed' | 'expired' | string;
  evidence_count?: number;
  anomaly_count?: number;
}

interface LinkedAnomalySummary {
  anomaly_id: number;
  rule_code: string;
  anomaly_type: string;
  severity: 'high' | 'medium' | 'low';
  period: string;
  explanation: string;
  workflow_status?: string;
}

interface AttendanceEvidenceDetailResponse {
  attendance: AttendanceRow & { is_immutable?: boolean };
  evidence: AttendanceEvidenceItem[];
  anomalies: LinkedAnomalySummary[];
}

interface AttendanceResponse {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  items: AttendanceRow[];
}

function renderAttendanceBadge(row: AttendanceRow) {
  if (row.status === 'on_leave') return <StatusBadge label="Nghỉ phép" variant="info" />;
  if (row.status === 'holiday') return <StatusBadge label="Ngày lễ" variant="dismissed" />;
  if (row.unexcused) return <StatusBadge label="Nghỉ không phép" variant="high" />;
  if (row.status === 'absent') return <StatusBadge label="Vắng" variant="high" />;
  if (row.status === 'present' && (!row.check_in || !row.check_out)) {
    return <StatusBadge label="Thiếu chấm công" variant="medium" />;
  }
  if (row.is_late === 1) return <StatusBadge label={`Đi muộn (+${row.late_minutes}p)`} variant="pending" />;
  return <StatusBadge label="Đúng giờ" variant="approved" />;
}

export const AttendancePage: React.FC = () => {
  const { user, selectedPeriod } = useAuth();
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [sourceFilter, setSourceFilter] = useState('all');
  const [page, setPage] = useState(1);
  const [resp, setResp] = useState<AttendanceResponse | null>(null);
  const [selectedRow, setSelectedRow] = useState<AttendanceRow | null>(null);
  const [detailData, setDetailData] = useState<AttendanceEvidenceDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const reqSeqRef = useRef(0);

  const loadEvidenceDetail = useCallback(async (recordId: number) => {
    setDetailLoading(true);
    setDetailError(null);
    try {
      const data = await apiFetch<AttendanceEvidenceDetailResponse>(
        `/attendance/${recordId}/evidence`
      );
      setDetailData(data);
    } catch (err) {
      setDetailData(null);
      setDetailError(
        err instanceof ApiError
          ? err.message
          : 'Không thể tải thông tin bằng chứng chấm công.'
      );
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const openDetailDrawer = (row: AttendanceRow) => {
    setSelectedRow(row);
    setDetailData(null);
    void loadEvidenceDetail(row.id);
  };

  const loadData = useCallback(async () => {
    const reqId = ++reqSeqRef.current;
    setLoading(true);
    setError(null);
    setResp(null);
    try {
      const qs = new URLSearchParams({
        period: selectedPeriod,
        status: statusFilter,
        page: String(page),
        page_size: '25',
      });
      if (sourceFilter !== 'all') qs.set('source', sourceFilter);
      if (search.trim()) qs.set('search', search.trim());
      const data = await apiFetch<AttendanceResponse>(`/attendance?${qs.toString()}`);
      if (reqId !== reqSeqRef.current) return;
      setResp(data);
    } catch (err) {
      if (reqId !== reqSeqRef.current) return;
      setResp(null);
      setError(err instanceof ApiError ? err.message : 'Không thể tải dữ liệu chấm công.');
    } finally {
      if (reqId === reqSeqRef.current) {
        setLoading(false);
      }
    }
  }, [selectedPeriod, statusFilter, sourceFilter, search, page]);

  useEffect(() => {
    setPage(1);
    setSelectedRow(null);
    setDetailData(null);
  }, [selectedPeriod, statusFilter, sourceFilter, search]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // Compact column layout eliminates desktop horizontal overflow while preserving every field
  const columns: ColumnDef<AttendanceRow>[] = [
    ...(user?.role !== 'employee'
      ? [
          {
            key: 'employee',
            header: 'Nhân viên',
            render: (r: AttendanceRow) => (
              <div className="min-w-[150px]">
                <p className="font-semibold text-slate-900 leading-tight">{r.full_name}</p>
                <p className="text-[11px] text-slate-500 mt-0.5">
                  <span className="font-mono">{r.employee_id}</span> · {r.department_name}
                </p>
              </div>
            ),
          },
        ]
      : [{ key: 'employee_id', header: 'Mã NV' }]),
    {
      key: 'work_date',
      header: 'Ngày làm',
      render: (r) => <span className="font-mono font-medium text-slate-800">{r.work_date}</span>,
    },
    {
      key: 'check_in',
      header: 'Giờ vào',
      render: (r) => (
        <span className="font-mono text-slate-700">{r.check_in ? r.check_in.slice(11, 19) : '—'}</span>
      ),
    },
    {
      key: 'check_out',
      header: 'Giờ ra',
      render: (r) => (
        <span className="font-mono text-slate-700">{r.check_out ? r.check_out.slice(11, 19) : '—'}</span>
      ),
    },
    {
      key: 'work_hours',
      header: 'Giờ công',
      render: (r) => <span className="font-semibold text-slate-900">{r.work_hours}h</span>,
    },
    { key: 'status', header: 'Trạng thái', render: renderAttendanceBadge },
    {
      key: 'evidence',
      header: 'Bằng chứng',
      render: (r) => (
        <div className="flex items-center gap-1.5">
          <EvidenceStatusBadge status={r.evidence_status} count={r.evidence_count} />
          {r.anomaly_count && r.anomaly_count > 0 ? (
            <span
              title={`${r.anomaly_count} cảnh báo R1–R8 trong kỳ`}
              className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md bg-amber-50 border border-amber-200 text-[10.5px] font-semibold text-amber-800"
            >
              <AlertTriangle className="w-3 h-3" />
              {r.anomaly_count}
            </span>
          ) : null}
        </div>
      ),
    },
    {
      key: 'source',
      header: 'Nguồn',
      render: (r) => (
        <div className="flex items-center justify-between gap-2">
          {r.source === 'face_kiosk' ? (
            <StatusBadge label="Face Kiosk" variant="info" showDot={false} />
          ) : (
            <span className="text-xs text-slate-600">{formatAttendanceSource(r.source)}</span>
          )}
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              openDetailDrawer(r);
            }}
            aria-label={`Xem chi tiết chấm công ngày ${r.work_date}`}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-brand-blue hover:underline"
          >
            <Eye className="w-3.5 h-3.5" />
            <span className="hidden xl:inline">Chi tiết</span>
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <AttendanceReviewTabs activeTab="attendance" />

      <PageHeader
        title={`Lịch sử chấm công — ${formatPeriodLabel(selectedPeriod)}`}
        subtitle="Quy chuẩn ca 08:30–17:30, nghỉ trưa 1 giờ (8h/ngày), ân hạn 5 phút. Nhấp từng dòng để xem bằng chứng xác minh & cảnh báo R1–R8."
        badge={
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-slate-100 border border-brand-border text-[11px] font-medium text-slate-600">
            <Lock className="w-3 h-3 text-slate-500" />
            Bản ghi chấm công gốc bất biến (chỉ đọc)
          </span>
        }
        actions={
          <Button
            variant="secondary"
            size="md"
            onClick={() => void loadData()}
            leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
          >
            Làm mới
          </Button>
        }
      />

      <FilterBar
        searchPlaceholder="Tìm mã NV hoặc họ tên..."
        searchValue={search}
        onSearchChange={user?.role !== 'employee' ? setSearch : undefined}
        selectLabel="Trạng thái"
        selectValue={statusFilter}
        onSelectChange={setStatusFilter}
        selectOptions={[
          { value: 'all', label: 'Tất cả trạng thái' },
          { value: 'on_time', label: 'Đúng giờ' },
          { value: 'late', label: 'Đi muộn (>5p)' },
          { value: 'missing_punch', label: 'Thiếu chấm công' },
          { value: 'on_leave', label: 'Nghỉ phép' },
          { value: 'absent', label: 'Vắng mặt' },
        ]}
        actions={
          <select
            aria-label="Lọc nguồn chấm công"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
            className="h-9 px-3 rounded-control border border-brand-border bg-slate-50/70 text-xs font-medium text-slate-700 hover:border-slate-300 focus:bg-white focus:outline-none focus:border-brand-blue"
          >
            <option value="all">Tất cả nguồn</option>
            <option value="face_kiosk">Face Kiosk</option>
            <option value="excel_import">Excel / CSV</option>
            <option value="manual">Thủ công</option>
            <option value="biometric">Sinh trắc học cũ</option>
            <option value="leave_system">Hệ thống nghỉ phép</option>
          </select>
        }
      />

      {error && <ErrorState message={error} onRetry={loadData} />}
      {loading ? (
        <LoadingSkeleton rows={6} />
      ) : (
        <DataTable
          columns={columns}
          data={resp?.items ?? []}
          rowKey={(r) => String(r.id)}
          onRowClick={openDetailDrawer}
          emptyTitle={
            search.trim() || statusFilter !== 'all' || sourceFilter !== 'all'
              ? `Không tìm thấy bản ghi chấm công phù hợp trong ${formatPeriodLabel(selectedPeriod)}`
              : `Chưa có dữ liệu chấm công trong ${formatPeriodLabel(selectedPeriod)}`
          }
          emptyDescription={
            search.trim() || statusFilter !== 'all' || sourceFilter !== 'all'
              ? 'Hãy thử thay đổi bộ lọc trạng thái, nguồn chấm công hoặc từ khóa tìm kiếm.'
              : 'Tháng này chưa ghi nhận bản ghi chấm công nào. Bạn có thể chọn các tháng trước trong bộ lọc kỳ tháng để xem dữ liệu lịch sử.'
          }
          pagination={
            resp
              ? {
                  page: resp.page,
                  pageSize: resp.page_size,
                  totalCount: resp.total,
                  onPageChange: setPage,
                }
              : undefined
          }
        />
      )}

      {/* Read-Only Attendance & Evidence Detail Drawer (STRICTLY NO EDIT FORM!) */}
      {selectedRow && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]"
          role="dialog"
          aria-modal="true"
          aria-label="Chi tiết chấm công và bằng chứng"
          onClick={() => setSelectedRow(null)}
        >
          <div
            data-testid="attendance-evidence-drawer"
            onClick={(e) => e.stopPropagation()}
            className="animate-ui-enter w-full max-w-lg bg-white h-full border-l border-brand-border shadow-popover flex flex-col"
          >
            <div className="px-6 py-4 border-b border-brand-border flex items-start justify-between gap-3 shrink-0">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Chi tiết ngày công {selectedRow.work_date}
                  {user?.role === 'hr' && <Link className="ml-2 text-brand-blue underline" to={'/timesheets?'+new URLSearchParams({period:selectedRow.work_date.slice(0,7),employee:selectedRow.employee_id,day:selectedRow.work_date})}>Đối chiếu ngày công</Link>}
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  {selectedRow.employee_id} · {selectedRow.full_name} ({selectedRow.department_name})
                </p>
              </div>
              <button
                type="button"
                aria-label="Đóng chi tiết ngày công"
                onClick={() => setSelectedRow(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-6 overflow-y-auto flex-1 space-y-5">
              <div className="rounded-control border border-slate-200 bg-slate-50 px-3.5 py-2.5 flex items-start gap-2.5 text-[11px] text-slate-600">
                <Lock className="w-3.5 h-3.5 text-slate-500 shrink-0 mt-0.5" />
                <span>
                  <strong>Dữ liệu chấm công gốc bất biến:</strong> không thể sửa giờ vào/ra hoặc ghi
                  đè bản ghi gốc. Mọi xác minh được thực hiện qua quy trình Xem xét bất thường &amp;
                  Giải trình.
                </span>
              </div>

              {/* Compact 4-Tile Attendance Metrics */}
              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-control border border-brand-border bg-slate-50/70 p-3">
                  <span className="text-[11px] text-slate-500 block">Giờ vào gốc (Check-in)</span>
                  <span className="mt-1 block font-mono text-sm font-semibold text-slate-900">
                    {detailLoading ? 'Đang tải…' : detailData?.attendance.check_in?.slice(11, 19) || 'Chưa ghi nhận'}
                  </span>
                </div>
                <div className="rounded-control border border-brand-border bg-slate-50/70 p-3">
                  <span className="text-[11px] text-slate-500 block">Giờ ra gốc (Check-out)</span>
                  <span className="mt-1 block font-mono text-sm font-semibold text-slate-900">
                    {detailLoading ? 'Đang tải…' : detailData?.attendance.check_out?.slice(11, 19) || 'Chưa ghi nhận'}
                  </span>
                </div>
                <div className="rounded-control border border-brand-border bg-slate-50/70 p-3">
                  <span className="text-[11px] text-slate-500 block">Giờ công tính được</span>
                  <span className="mt-1 block text-sm font-bold text-brand-blue tabular-nums">
                    {selectedRow.work_hours} giờ
                  </span>
                </div>
                <div className="rounded-control border border-brand-border bg-slate-50/70 p-3">
                  <span className="text-[11px] text-slate-500 block">Số phút đi muộn (&gt;5p)</span>
                  <span className="mt-1 block text-sm font-semibold text-slate-900 tabular-nums">
                    {selectedRow.late_minutes} phút
                  </span>
                </div>
              </div>

              <dl className="space-y-2 text-xs">
                <div className="flex justify-between items-center py-2 border-b border-slate-100">
                  <dt className="text-slate-500">Trạng thái</dt>
                  <dd>{renderAttendanceBadge(selectedRow)}</dd>
                </div>
                <div className="flex justify-between items-center py-2 border-b border-slate-100">
                  <dt className="text-slate-500">Nguồn dữ liệu</dt>
                  <dd className="font-medium text-slate-800">{formatAttendanceSource(selectedRow.source)}</dd>
                </div>
                <div className="flex justify-between items-center py-2">
                  <dt className="text-slate-500">Dấu thời gian đầy đủ</dt>
                  <dd className="font-mono text-[11px] text-slate-600">
                    {selectedRow.check_in ?? '—'} → {selectedRow.check_out ?? '—'}
                  </dd>
                </div>
              </dl>

              {/* Evidence Viewer Section */}
              <section className="pt-4 border-t border-brand-border space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <h4 className="text-xs font-semibold text-slate-900 flex items-center gap-1.5">
                    <Camera className="w-4 h-4 text-brand-blue" />
                    <span>Bằng chứng xác minh chấm công</span>
                  </h4>
                  <EvidenceStatusBadge
                    status={selectedRow.evidence_status}
                    count={selectedRow.evidence_count}
                  />
                </div>

                <EvidenceViewerSection
                  evidence={detailData?.evidence ?? []}
                  loading={detailLoading}
                  error={detailError}
                  onRetry={() => void loadEvidenceDetail(selectedRow.id)}
                />
              </section>

              {/* Associated R1–R8 Anomalies */}
              {detailData && detailData.anomalies.length > 0 && (
                <section className="pt-4 border-t border-brand-border space-y-2.5">
                  <h4 className="text-xs font-semibold text-slate-900 flex items-center gap-1.5">
                    <AlertTriangle className="w-4 h-4 text-brand-amber" />
                    <span>Cảnh báo R1–R8 liên quan trong kỳ ({detailData.anomalies.length})</span>
                  </h4>
                  <div className="space-y-2">
                    {detailData.anomalies.map((an) => (
                      <Link
                        key={an.anomaly_id}
                        to={`/anomalies/${an.anomaly_id}`}
                        onClick={() => setSelectedRow(null)}
                        className="block rounded-card border border-amber-200/90 bg-amber-50/50 p-3.5 hover:bg-amber-50 transition-colors text-xs"
                      >
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span className="font-semibold text-slate-900">
                            {an.rule_code} · Kỳ {an.period}
                          </span>
                          <StatusBadge label={an.workflow_status ?? an.severity} variant={an.severity} />
                        </div>
                        <p className="text-[11px] text-slate-600 line-clamp-2 leading-relaxed">
                          {an.explanation}
                        </p>
                        <span className="mt-1.5 inline-block text-[11px] font-semibold text-brand-blue">
                          Mở quy trình xem xét →
                        </span>
                      </Link>
                    ))}
                  </div>
                </section>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default AttendancePage;

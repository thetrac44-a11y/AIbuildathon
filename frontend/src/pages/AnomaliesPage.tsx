import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  Clock,
  RefreshCw,
  ShieldAlert,
  X,
  CheckCircle2,
  EyeOff,
  Building2,
  UserCheck,
  Calendar,
  Camera,
  MessageSquare,
  Send,
  ShieldCheck,
  Lock,
  ScrollText,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { hasPermission } from '../config/navigation';
import { apiFetch, ApiError } from '../lib/api';
import { BusinessEvidence } from '../components/anomalies/BusinessEvidence';
import { AttendanceReviewTabs } from '../components/attendance/AttendanceReviewTabs';
import {
  AttendanceEvidenceItem,
  EvidenceStatusBadge,
  EvidenceViewerSection,
} from '../components/attendance/EvidenceDetailModal';
import { formatPeriodVN } from '../utils/businessEvidence';
import { KpiCard } from '../components/ui/KpiCard';
import { FilterBar } from '../components/ui/FilterBar';
import { DataTable, ColumnDef } from '../components/ui/DataTable';
import { StatusBadge, BadgeVariant } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { PageHeader } from '../components/ui/Card';
import { Button } from '../components/ui/Button';

type WorkflowStatus =
  | 'PENDING_REVIEW'
  | 'IN_REVIEW'
  | 'WAITING_EMPLOYEE'
  | 'RESOLVED_VALID'
  | 'RESOLVED_INVALID'
  | 'NEEDS_FOLLOW_UP';

interface AnomalyRow {
  anomaly_id: number;
  employee_id: string | null;
  full_name: string | null;
  department_id: string | null;
  department_name: string | null;
  scope_type: 'employee' | 'department';
  rule_code: string;
  anomaly_type: string;
  severity: 'high' | 'medium' | 'low';
  period: string;
  evidence_data: Record<string, unknown>;
  explanation: string;
  review_status: 'open' | 'confirmed' | 'dismissed';
  workflow_status?: WorkflowStatus;
  reviewed_by: string | null;
  review_note: string | null;
  conclusion_reason?: string | null;
  internal_note?: string | null;
  assigned_reviewer_user_id?: string | null;
  assigned_reviewer_name?: string | null;
  explanation_requested_at?: string | null;
  explanation_requested_by_name?: string | null;
  explanation_request_note?: string | null;
  employee_explanation?: string | null;
  employee_explained_at?: string | null;
  evidence_status?: string;
  evidence_count?: number;
  detected_at: string;
  can_review: boolean;
  can_request_explanation?: boolean;
  can_submit_explanation?: boolean;
}

interface LinkedAttendanceRecord {
  id: number;
  employee_id: string;
  full_name: string;
  work_date: string;
  check_in: string | null;
  check_out: string | null;
  work_hours: number;
  status: string;
  source: string;
}

interface ReviewerOption {
  user_id: string;
  username: string;
  employee_id: string;
  full_name: string;
  role: string;
  department_name: string;
}

interface InlineAuditEntry {
  audit_id: number;
  actor_name: string;
  actor_role: string;
  action: string;
  previous_status: string | null;
  new_status: string | null;
  note: string | null;
  created_at: string;
}

interface AnomaliesResponse {
  total: number;
  summary: {
    total: number;
    open: number;
    confirmed: number;
    dismissed: number;
    high: number;
    medium: number;
    low: number;
  };
  items: AnomalyRow[];
}

const RULE_TITLES: Record<string, string> = {
  R1: 'Đi muộn lặp lại',
  R2: 'Thiếu chấm công',
  R3: 'Làm thiếu giờ chuẩn',
  R4: 'Nghỉ sát ngày lễ',
  R5: 'Nghỉ trùng phòng ban',
  R6: 'Giờ chấm trùng từng giây',
  R7: 'Chấm công ngày nghỉ',
  R8: 'Vượt quỹ phép năm',
};

const SEV_VN: Record<string, string> = { high: 'Cao', medium: 'Trung bình', low: 'Thấp' };

const WORKFLOW_VN: Record<string, { label: string; variant: BadgeVariant }> = {
  PENDING_REVIEW: { label: 'Chờ xem xét', variant: 'open' },
  IN_REVIEW: { label: 'Đang kiểm tra', variant: 'info' },
  WAITING_EMPLOYEE: { label: 'Chờ giải trình', variant: 'pending' },
  RESOLVED_VALID: { label: 'Hợp lệ', variant: 'approved' },
  RESOLVED_INVALID: { label: 'Không hợp lệ', variant: 'confirmed' },
  NEEDS_FOLLOW_UP: { label: 'Cần bổ sung', variant: 'medium' },
  // Legacy fallback keys
  open: { label: 'Mở', variant: 'open' },
  confirmed: { label: 'Đã xác nhận', variant: 'confirmed' },
  dismissed: { label: 'Đã bỏ qua', variant: 'dismissed' },
};

const AUDIT_ACTION_VN: Record<string, string> = {
  review_status_updated: 'Cập nhật trạng thái',
  explanation_requested: 'Yêu cầu nhân viên giải trình',
  explanation_submitted: 'Nhân viên gửi giải trình',
  evidence_viewed: 'Xem bằng chứng',
};

export const AnomaliesPage: React.FC = () => {
  const { user, selectedPeriod, showToast } = useAuth();
  const { anomalyId } = useParams<{ anomalyId?: string }>();
  const navigate = useNavigate();
  const [data, setData] = useState<AnomaliesResponse | null>(null);
  // BUG-01: Default to false so AnomaliesPage syncs strictly with Topbar selectedPeriod (matching Dashboard)
  const [filterAllPeriods, setFilterAllPeriods] = useState(false);
  const [severity, setSeverity] = useState('all');
  const [ruleCode, setRuleCode] = useState('all');
  const [reviewStatus, setReviewStatus] = useState('all');
  const [workflowFilter, setWorkflowFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [selected, setSelected] = useState<AnomalyRow | null>(null);

  // Review workflow form state (HR / Manager)
  const [selectedWorkflow, setSelectedWorkflow] = useState<WorkflowStatus>('IN_REVIEW');
  const [reviewNote, setReviewNote] = useState('');
  const [internalNote, setInternalNote] = useState('');
  const [assignedReviewer, setAssignedReviewer] = useState('');
  const [reviewers, setReviewers] = useState<ReviewerOption[]>([]);
  const [submitting, setSubmitting] = useState(false);

  // Explanation request (HR/Manager) & submission (Employee)
  const [explanationReqNote, setExplanationReqNote] = useState('');
  const [sendingExpReq, setSendingExpReq] = useState(false);
  const [employeeExpText, setEmployeeExpText] = useState('');
  const [sendingEmpExp, setSendingEmpExp] = useState(false);

  // Evidence & inline audit trail for selected anomaly
  const [linkedAttendance, setLinkedAttendance] = useState<LinkedAttendanceRecord[]>([]);
  const [linkedEvidence, setLinkedEvidence] = useState<AttendanceEvidenceItem[]>([]);
  const [evidenceLoading, setEvidenceLoading] = useState(false);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);
  const [inlineAudit, setInlineAudit] = useState<InlineAuditEntry[]>([]);

  const hydrateSelectedForm = useCallback((item: AnomalyRow) => {
    setSelectedWorkflow(item.workflow_status ?? 'PENDING_REVIEW');
    setReviewNote(item.conclusion_reason ?? item.review_note ?? '');
    setInternalNote(item.internal_note ?? '');
    setAssignedReviewer(item.assigned_reviewer_user_id ?? '');
    setExplanationReqNote('');
    setEmployeeExpText(item.employee_explanation ?? '');
  }, []);

  const loadSelectedSupplements = useCallback(
    async (item: AnomalyRow) => {
      setEvidenceLoading(true);
      setEvidenceError(null);
      try {
        const res = await apiFetch<{
          attendance_records: LinkedAttendanceRecord[];
          evidence: AttendanceEvidenceItem[];
        }>(`/anomalies/${item.anomaly_id}/evidence`);
        setLinkedAttendance(
          Array.isArray(res.attendance_records)
            ? res.attendance_records.filter((r) => Boolean(r && typeof r.id === 'number'))
            : []
        );
        setLinkedEvidence(
          Array.isArray(res.evidence)
            ? res.evidence.filter((e) => Boolean(e && typeof e.evidence_id === 'number'))
            : []
        );
      } catch (err) {
        setLinkedAttendance([]);
        setLinkedEvidence([]);
        setEvidenceError(
          err instanceof ApiError ? err.message : 'Không thể tải bằng chứng chấm công liên quan.'
        );
      } finally {
        setEvidenceLoading(false);
      }

      if (user?.role !== 'employee') {
        try {
          const auditRes = await apiFetch<{ items: InlineAuditEntry[] }>(
            `/attendance-review/audit-history?anomaly_id=${item.anomaly_id}&limit=20`
          );
          setInlineAudit(
            Array.isArray(auditRes.items)
              ? auditRes.items.filter((a) => Boolean(a && typeof a.audit_id === 'number' && a.action))
              : []
          );
        } catch {
          setInlineAudit([]);
        }
      } else {
        setInlineAudit([]);
      }
    },
    [user?.role]
  );

  const loadAnomalies = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({
        severity,
        rule_code: ruleCode,
        review_status: reviewStatus,
      });
      if (workflowFilter !== 'all') qs.set('workflow_status', workflowFilter);
      if (!filterAllPeriods) qs.set('period', selectedPeriod);
      if (search.trim()) qs.set('search', search.trim());
      const res = await apiFetch<AnomaliesResponse>(`/anomalies?${qs.toString()}`);
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải danh sách cảnh báo.');
    } finally {
      setLoading(false);
    }
  }, [severity, ruleCode, reviewStatus, workflowFilter, filterAllPeriods, selectedPeriod, search]);

  useEffect(() => {
    void loadAnomalies();
  }, [loadAnomalies]);

  // Load eligible reviewers once for HR / Manager
  useEffect(() => {
    if (!hasPermission(user, 'anomaly.review')) return;
    apiFetch<{ items: ReviewerOption[] }>('/attendance-review/reviewers')
      .then((res) =>
        setReviewers(
          Array.isArray(res.items)
            ? res.items.filter((r) => Boolean(r && r.user_id && r.full_name && r.role))
            : []
        )
      )
      .catch(() => setReviewers([]));
  }, [user]);

  // BUG-09: Load specific anomaly detail from direct URL /anomalies/:anomalyId with 403/404 handling
  useEffect(() => {
    if (!anomalyId) {
      setDetailError(null);
      return;
    }
    const parsedId = Number(anomalyId);
    if (!Number.isInteger(parsedId) || parsedId <= 0) {
      setSelected(null);
      setDetailError('Mã cảnh báo trong đường dẫn không hợp lệ.');
      return;
    }

    let cancelled = false;
    setDetailError(null);
    apiFetch<AnomalyRow>(`/anomalies/${parsedId}`)
      .then((item) => {
        if (cancelled) return;
        setSelected(item);
        hydrateSelectedForm(item);
        void loadSelectedSupplements(item);
      })
      .catch((err) => {
        if (cancelled) return;
        setSelected(null);
        setDetailError(
          err instanceof ApiError
            ? err.message
            : 'Không thể tải chi tiết cảnh báo bất thường.'
        );
      });

    return () => {
      cancelled = true;
    };
  }, [anomalyId, hydrateSelectedForm, loadSelectedSupplements]);

  const closeDetailModal = () => {
    setSelected(null);
    setDetailError(null);
    setLinkedAttendance([]);
    setLinkedEvidence([]);
    setInlineAudit([]);
    if (anomalyId) {
      navigate('/anomalies', { replace: true });
    }
  };

  const handleScan = async () => {
    setScanning(true);
    try {
      const res = await apiFetch<{ total_detected: number; inserted: number }>('/anomalies/scan', {
        method: 'POST',
      });
      showToast(`Đã quét 8 quy tắc R1–R8: phát hiện ${res.total_detected} cảnh báo (${res.inserted} mới).`, 'success');
      void loadAnomalies();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Quét bất thường thất bại.', 'error');
    } finally {
      setScanning(false);
    }
  };

  const handleReview = async (
    target: { review_status?: 'confirmed' | 'dismissed' | 'open'; workflow_status?: WorkflowStatus }
  ) => {
    if (!selected) return;
    setSubmitting(true);
    try {
      const payload: Record<string, unknown> = {
        ...target,
        review_note: reviewNote,
      };
      if (target.workflow_status) {
        payload.conclusion_reason = reviewNote;
      }
      if (internalNote.trim() || (selected.internal_note ?? '') !== internalNote) {
        payload.internal_note = internalNote;
      }
      if (assignedReviewer || (selected.assigned_reviewer_user_id ?? '') !== assignedReviewer) {
        payload.assigned_reviewer_user_id = assignedReviewer || null;
      }
      const res = await apiFetch<{ status: string; anomaly: AnomalyRow }>(
        `/anomalies/${selected.anomaly_id}/review`,
        {
          method: 'POST',
          body: JSON.stringify(payload),
        }
      );
      showToast('Đã cập nhật trạng thái xem xét cảnh báo (dữ liệu chấm công gốc giữ nguyên).', 'success');
      if (target.review_status === 'confirmed' || target.review_status === 'dismissed') {
        closeDetailModal();
      } else if (res?.anomaly) {
        setSelected(res.anomaly);
        hydrateSelectedForm(res.anomaly);
        void loadSelectedSupplements(res.anomaly);
      }
      void loadAnomalies();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể cập nhật trạng thái cảnh báo.', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRequestExplanation = async () => {
    if (!selected) return;
    if (explanationReqNote.trim().length < 3) {
      showToast('Vui lòng nhập nội dung yêu cầu giải trình (tối thiểu 3 ký tự).', 'error');
      return;
    }
    setSendingExpReq(true);
    try {
      await apiFetch(`/anomalies/${selected.anomaly_id}/request-explanation`, {
        method: 'POST',
        body: JSON.stringify({ request_note: explanationReqNote.trim() }),
      });
      showToast('Đã gửi yêu cầu giải trình tới nhân viên.', 'success');
      const refreshed = await apiFetch<AnomalyRow>(`/anomalies/${selected.anomaly_id}`);
      setSelected(refreshed);
      hydrateSelectedForm(refreshed);
      void loadSelectedSupplements(refreshed);
      void loadAnomalies();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể gửi yêu cầu giải trình.', 'error');
    } finally {
      setSendingExpReq(false);
    }
  };

  const handleSubmitEmployeeExplanation = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    if (employeeExpText.trim().length < 3) {
      showToast('Vui lòng nhập nội dung giải trình (tối thiểu 3 ký tự).', 'error');
      return;
    }
    setSendingEmpExp(true);
    try {
      await apiFetch(`/anomalies/${selected.anomaly_id}/explanation`, {
        method: 'POST',
        body: JSON.stringify({ explanation: employeeExpText.trim() }),
      });
      showToast('Đã gửi giải trình tới bộ phận Nhân sự / Quản lý.', 'success');
      const refreshed = await apiFetch<AnomalyRow>(`/anomalies/${selected.anomaly_id}`);
      setSelected(refreshed);
      hydrateSelectedForm(refreshed);
      void loadAnomalies();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể gửi giải trình.', 'error');
    } finally {
      setSendingEmpExp(false);
    }
  };

  const columns: ColumnDef<AnomalyRow>[] = [
    {
      key: 'target',
      header: 'Đối tượng',
      render: (r) =>
        r.scope_type === 'department' ? (
          <div className="flex items-center gap-2">
            <StatusBadge label="Cấp phòng" variant="info" />
            <span className="font-semibold">{r.department_name}</span>
          </div>
        ) : (
          <span>
            <strong>{r.employee_id}</strong> · {r.full_name}
          </span>
        ),
    },
    {
      key: 'rule_code',
      header: 'Quy tắc (R1–R8)',
      render: (r) => (
        <span>
          <strong>{r.rule_code}</strong> – {RULE_TITLES[r.rule_code] ?? r.anomaly_type}
        </span>
      ),
    },
    { key: 'period', header: 'Kỳ' },
    {
      key: 'severity',
      header: 'Mức độ',
      render: (r) => <StatusBadge label={SEV_VN[r.severity]} variant={r.severity} />,
    },
    {
      key: 'evidence',
      header: 'Bằng chứng',
      render: (r) => <EvidenceStatusBadge status={r.evidence_status} count={r.evidence_count} />,
    },
    {
      key: 'review_status',
      header: 'Trạng thái xem xét',
      render: (r) => {
        const key = r.workflow_status ?? r.review_status;
        const st = WORKFLOW_VN[key] ?? { label: key, variant: 'info' as BadgeVariant };
        return <StatusBadge label={st.label} variant={st.variant} />;
      },
    },
  ];

  return (
    <div className="space-y-5">
      <AttendanceReviewTabs activeTab="anomalies" />

      <PageHeader
        title="Trung tâm Xem xét Bất thường (R1–R8)"
        subtitle="Phát hiện tự động các dấu hiệu bất thường chấm công và nghỉ phép để HR/Quản lý xác minh — cảnh báo không chặn chấm công."
        actions={
          hasPermission(user, 'anomaly.review') ? (
            <Button
              variant="primary"
              size="md"
              disabled={scanning}
              onClick={handleScan}
              leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${scanning ? 'animate-spin' : ''}`} />}
            >
              Quét R1–R8
            </Button>
          ) : undefined
        }
      />

      {data && (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          <KpiCard
            title="Tổng cảnh báo (R1–R8)"
            value={data.summary.total}
            subtitle={filterAllPeriods ? 'Phạm vi: Tất cả kỳ (6 tháng)' : `Phạm vi: Kỳ ${selectedPeriod}`}
            tone="blue"
            icon={<AlertTriangle className="w-4 h-4" />}
          />
          <KpiCard
            title="Mức độ cao"
            value={data.summary.high}
            subtitle={`${data.summary.medium} trung bình · ${data.summary.low} thấp`}
            tone="red"
            icon={<ShieldAlert className="w-4 h-4" />}
          />
          <KpiCard
            title="Đang mở (chờ xem xét)"
            value={data.summary.open}
            subtitle={filterAllPeriods ? 'Tất cả kỳ' : `Khớp Dashboard kỳ ${selectedPeriod}`}
            tone="amber"
            icon={<Clock className="w-4 h-4" />}
          />
          <KpiCard
            title="Đã xác nhận xử lý"
            value={data.summary.confirmed}
            subtitle={`Đã bỏ qua: ${data.summary.dismissed}`}
            tone="green"
            icon={<CheckCircle2 className="w-4 h-4" />}
          />
        </div>
      )}

      <FilterBar
        searchPlaceholder="Tìm mã NV, tên hoặc phòng ban..."
        searchValue={search}
        onSearchChange={user?.role !== 'employee' ? setSearch : undefined}
        selectLabel="Mức độ"
        selectValue={severity}
        onSelectChange={setSeverity}
        selectOptions={[
          { value: 'all', label: 'Tất cả mức độ' },
          { value: 'high', label: 'Cao' },
          { value: 'medium', label: 'Trung bình' },
          { value: 'low', label: 'Thấp' },
        ]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Lọc quy tắc R1–R8"
              value={ruleCode}
              onChange={(e) => setRuleCode(e.target.value)}
              className="h-9 px-3 text-xs rounded-control border border-brand-border bg-slate-50/70 text-slate-800 font-medium hover:border-slate-300 focus:bg-white focus:outline-none focus:border-brand-blue"
            >
              <option value="all">Tất cả quy tắc</option>
              {Object.entries(RULE_TITLES).map(([code, label]) => (
                <option key={code} value={code}>
                  {code}: {label}
                </option>
              ))}
            </select>
            <select
              aria-label="Lọc trạng thái quy trình xem xét"
              value={workflowFilter}
              onChange={(e) => {
                setWorkflowFilter(e.target.value);
                setReviewStatus('all');
              }}
              className="h-9 px-3 text-xs rounded-control border border-brand-border bg-slate-50/70 text-slate-800 font-medium hover:border-slate-300 focus:bg-white focus:outline-none focus:border-brand-blue"
            >
              <option value="all">Tất cả quy trình</option>
              <option value="PENDING_REVIEW">Chờ xem xét</option>
              <option value="IN_REVIEW">Đang kiểm tra</option>
              <option value="WAITING_EMPLOYEE">Chờ giải trình</option>
              <option value="RESOLVED_VALID">Kết luận: Hợp lệ</option>
              <option value="RESOLVED_INVALID">Kết luận: Không hợp lệ</option>
              <option value="NEEDS_FOLLOW_UP">Cần bổ sung</option>
            </select>
            <label className="inline-flex items-center gap-1.5 h-9 px-2.5 rounded-control border border-brand-border bg-white text-xs font-medium text-slate-600 cursor-pointer hover:bg-slate-50 whitespace-nowrap">
              <input
                type="checkbox"
                checked={filterAllPeriods}
                onChange={(e) => setFilterAllPeriods(e.target.checked)}
                className="rounded border-slate-300 text-brand-blue focus:ring-brand-blue"
              />
              Tất cả kỳ (6 tháng)
            </label>
          </div>
        }
      />

      {detailError && (
        <ErrorState
          title="Không thể mở chi tiết cảnh báo"
          message={detailError}
          onRetry={() => {
            setDetailError(null);
            navigate('/anomalies', { replace: true });
          }}
        />
      )}

      {error && <ErrorState message={error} onRetry={loadAnomalies} />}
      {loading ? (
        <LoadingSkeleton rows={5} />
      ) : (
        <DataTable
          columns={columns}
          data={data?.items ?? []}
          rowKey={(r) => String(r.anomaly_id)}
          clientPageSize={20}
          onRowClick={(r) => {
            setSelected(r);
            hydrateSelectedForm(r);
            void loadSelectedSupplements(r);
            navigate(`/anomalies/${r.anomaly_id}`);
          }}
        />
      )}

      {/* Detail Modal: Business Evidence + Original Attendance + Visual Evidence + 6-State Review & Explanation */}
      {selected && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-3xl rounded-card border border-brand-border bg-white p-6 shadow-2xl space-y-4 max-h-[92vh] overflow-y-auto">
            {/* 1. Tiêu đề và mức độ cảnh báo */}
            <div className="flex items-start justify-between gap-3 pb-3 border-b border-brand-border">
              <div>
                <div className="flex flex-wrap items-center gap-2 mb-2">
                  <StatusBadge label={`Mức độ ${SEV_VN[selected.severity] ?? selected.severity}`} variant={selected.severity} />
                  <StatusBadge
                    label={selected.scope_type === 'department' ? 'Cảnh báo cấp phòng ban' : 'Cảnh báo cấp cá nhân'}
                    variant="info"
                  />
                  <StatusBadge
                    label={
                      WORKFLOW_VN[selected.workflow_status ?? selected.review_status]?.label ??
                      selected.workflow_status ??
                      selected.review_status
                    }
                    variant={
                      WORKFLOW_VN[selected.workflow_status ?? selected.review_status]?.variant ?? 'info'
                    }
                  />
                </div>
                <h3 className="text-base font-bold text-slate-900">
                  {selected.rule_code} – {RULE_TITLES[selected.rule_code] ?? selected.anomaly_type}
                </h3>
              </div>
              <button
                type="button"
                aria-label="Đóng cửa sổ chi tiết cảnh báo"
                onClick={closeDetailModal}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* 2. Thông tin nhân viên / phòng ban liên quan */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 rounded-xl border border-brand-border bg-brand-bg/60 px-4 py-3 text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <Building2 className="w-4 h-4 text-brand-blue shrink-0" />
                <div className="min-w-0">
                  <p className="text-[10px] uppercase tracking-wide text-slate-500 font-semibold">Phòng ban</p>
                  <p className="font-semibold text-slate-900 truncate">{selected.department_name || 'Chưa xác định'}</p>
                </div>
              </div>
              <div className="flex items-center gap-2 min-w-0">
                <UserCheck className="w-4 h-4 text-brand-teal shrink-0" />
                <div className="min-w-0">
                  <p className="text-[10px] uppercase tracking-wide text-slate-500 font-semibold">Đối tượng</p>
                  <p className="font-semibold text-slate-900 truncate">
                    {selected.scope_type === 'department'
                      ? `Tập thể phòng ${selected.department_name || ''}`
                      : `${selected.full_name || 'Nhân sự'} (${selected.employee_id || '—'})`}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2 min-w-0">
                <Calendar className="w-4 h-4 text-slate-500 shrink-0" />
                <div className="min-w-0">
                  <p className="text-[10px] uppercase tracking-wide text-slate-500 font-semibold">Kỳ ghi nhận</p>
                  <p className="font-semibold text-slate-900 truncate">{formatPeriodVN(selected.period)}</p>
                </div>
              </div>
            </div>

            {/* 3 & 4. Khối Bằng chứng xác minh nghiệp vụ + Nhận xét */}
            <BusinessEvidence anomaly={selected} />

            {/* 4B. Bản ghi chấm công gốc (chỉ đọc) & Ảnh bằng chứng */}
            <section className="rounded-xl border border-brand-border bg-white p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-brand-border/80">
                <h4 className="text-xs font-bold text-slate-900 flex items-center gap-1.5">
                  <Camera className="w-4 h-4 text-brand-blue" />
                  <span>Bản ghi chấm công gốc &amp; Ảnh bằng chứng</span>
                </h4>
                <span className="inline-flex items-center gap-1 text-[10.5px] font-medium text-slate-500">
                  <Lock className="w-3 h-3" /> Chỉ đọc · Không thay đổi công gốc
                </span>
              </div>

              {linkedAttendance.length > 0 && (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs border-collapse">
                    <thead>
                      <tr className="border-b border-brand-border text-left text-[11px] text-slate-500">
                        <th className="py-1.5 pr-3">Ngày</th>
                        <th className="py-1.5 pr-3">Giờ vào gốc</th>
                        <th className="py-1.5 pr-3">Giờ ra gốc</th>
                        <th className="py-1.5 pr-3">Giờ công</th>
                        <th className="py-1.5">Nguồn</th>
                      </tr>
                    </thead>
                    <tbody>
                      {linkedAttendance.slice(0, 5).map((att) => (
                        <tr key={att.id} className="border-b border-brand-border/50 last:border-0">
                          <td className="py-1.5 pr-3 font-mono font-medium">{user?.role === 'hr' ?
                            <button className="text-brand-blue underline" onClick={() => navigate('/timesheets?'+new URLSearchParams({period:att.work_date.slice(0,7),employee:att.employee_id,day:att.work_date}))}>{att.work_date} · Đối chiếu</button> : att.work_date}</td>
                          <td className="py-1.5 pr-3 font-mono">{att.check_in ? att.check_in.slice(11) : '—'}</td>
                          <td className="py-1.5 pr-3 font-mono">{att.check_out ? att.check_out.slice(11) : '—'}</td>
                          <td className="py-1.5 pr-3 font-semibold">{att.work_hours}h</td>
                          <td className="py-1.5 text-slate-600">{att.source}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <EvidenceViewerSection
                evidence={linkedEvidence}
                loading={evidenceLoading}
                error={evidenceError}
                onRetry={() => void loadSelectedSupplements(selected)}
                compact
              />
            </section>

            {/* 4C. Luồng giải trình nhân viên */}
            {(selected.explanation_request_note ||
              selected.employee_explanation ||
              selected.can_request_explanation ||
              selected.can_submit_explanation) && (
              <section
                data-testid="employee-explanation-section"
                className="rounded-xl border border-indigo-200/80 bg-indigo-50/40 p-4 space-y-3 text-xs"
              >
                <div className="flex items-center gap-1.5 font-bold text-slate-900">
                  <MessageSquare className="w-4 h-4 text-indigo-600" />
                  <span>Giải trình của nhân viên</span>
                </div>

                {selected.explanation_request_note && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50/80 px-3 py-2 text-amber-950">
                    <p className="text-[11px] font-semibold">
                      Yêu cầu giải trình
                      {selected.explanation_requested_by_name
                        ? ` từ ${selected.explanation_requested_by_name}`
                        : ''}
                      {selected.explanation_requested_at ? ` (${selected.explanation_requested_at})` : ''}:
                    </p>
                    <p className="mt-0.5">{selected.explanation_request_note}</p>
                  </div>
                )}

                {selected.employee_explanation && (
                  <div className="rounded-lg border border-emerald-200 bg-emerald-50/80 px-3 py-2 text-emerald-950">
                    <p className="text-[11px] font-semibold">
                      Phản hồi giải trình của nhân viên
                      {selected.employee_explained_at ? ` (${selected.employee_explained_at})` : ''}:
                    </p>
                    <p className="mt-0.5">{selected.employee_explanation}</p>
                  </div>
                )}

                {/* Employee submission form (own anomaly ONLY — zero access to internal_note!) */}
                {selected.can_submit_explanation && (
                  <form onSubmit={handleSubmitEmployeeExplanation} className="space-y-2 pt-1">
                    <label htmlFor="employee-explanation-input" className="block font-semibold text-slate-700">
                      Nội dung giải trình của bạn
                    </label>
                    <textarea
                      id="employee-explanation-input"
                      rows={2}
                      required
                      minLength={3}
                      value={employeeExpText}
                      onChange={(e) => setEmployeeExpText(e.target.value)}
                      placeholder="VD: Ngày Chủ Nhật tôi đến văn phòng hoàn thiện báo cáo theo yêu cầu dự án..."
                      className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border bg-white focus:outline-none focus:border-brand-blue"
                    />
                    <div className="flex justify-end">
                      <button
                        type="submit"
                        disabled={sendingEmpExp}
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-brand-blue text-white font-semibold hover:bg-blue-700 disabled:opacity-50"
                      >
                        <Send className="w-3.5 h-3.5" />
                        {sendingEmpExp ? 'Đang gửi...' : 'Gửi giải trình'}
                      </button>
                    </div>
                  </form>
                )}

                {/* HR / Manager request explanation trigger */}
                {selected.can_request_explanation && (
                  <div className="space-y-2 pt-2 border-t border-indigo-200/70">
                    <label htmlFor="request-explanation-input" className="block font-semibold text-slate-700">
                      Gửi yêu cầu giải trình tới nhân viên
                    </label>
                    <div className="flex flex-col sm:flex-row gap-2">
                      <input
                        id="request-explanation-input"
                        type="text"
                        value={explanationReqNote}
                        onChange={(e) => setExplanationReqNote(e.target.value)}
                        placeholder="VD: Vui lòng nêu rõ lý do chấm công ngoài khung giờ / ngày nghỉ..."
                        className="flex-1 px-3 py-1.5 text-xs rounded-lg border border-brand-border bg-white"
                      />
                      <button
                        type="button"
                        disabled={sendingExpReq}
                        onClick={() => void handleRequestExplanation()}
                        className="inline-flex items-center justify-center gap-1.5 px-3.5 py-1.5 rounded-lg border border-indigo-300 bg-white text-indigo-800 font-semibold hover:bg-indigo-50 disabled:opacity-50"
                      >
                        <Send className="w-3.5 h-3.5" />
                        {sendingExpReq ? 'Đang gửi...' : 'Yêu cầu giải trình'}
                      </button>
                    </div>
                  </div>
                )}
              </section>
            )}

            {/* 5 & 6. Quy trình xem xét của HR / Quản lý (6 trạng thái, KHÔNG sửa công gốc) */}
            {selected.can_review ? (
              <div className="pt-3 border-t border-brand-border space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                  <div>
                    <label htmlFor="anomaly-workflow-status" className="block font-semibold text-slate-700 mb-1">
                      Trạng thái xem xét
                    </label>
                    <select
                      id="anomaly-workflow-status"
                      value={selectedWorkflow}
                      onChange={(e) => setSelectedWorkflow(e.target.value as WorkflowStatus)}
                      className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border bg-white"
                    >
                      <option value="PENDING_REVIEW">PENDING_REVIEW – Chờ HR xem xét</option>
                      <option value="IN_REVIEW">IN_REVIEW – Đang kiểm tra</option>
                      <option value="WAITING_EMPLOYEE">WAITING_EMPLOYEE – Chờ nhân viên giải trình</option>
                      <option value="RESOLVED_VALID">RESOLVED_VALID – Kết luận hợp lệ</option>
                      <option value="RESOLVED_INVALID">RESOLVED_INVALID – Kết luận không hợp lệ</option>
                      <option value="NEEDS_FOLLOW_UP">NEEDS_FOLLOW_UP – Cần bổ sung thông tin</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="anomaly-reviewer-select" className="block font-semibold text-slate-700 mb-1">
                      Phân công người xem xét
                    </label>
                    <select
                      id="anomaly-reviewer-select"
                      value={assignedReviewer}
                      onChange={(e) => setAssignedReviewer(e.target.value)}
                      className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border bg-white"
                    >
                      <option value="">Chưa phân công cụ thể</option>
                      {reviewers.map((rev) => (
                        <option key={rev.user_id} value={rev.user_id}>
                          {rev.full_name} ({(rev.role ?? '').toUpperCase()} · {rev.department_name ?? ''})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div>
                  <label htmlFor="anomaly-review-note" className="block text-xs font-semibold text-slate-700 mb-1">
                    Ghi chú xem xét của quản lý / HR (Lý do kết luận)
                  </label>
                  <textarea
                    id="anomaly-review-note"
                    rows={2}
                    value={reviewNote}
                    onChange={(e) => setReviewNote(e.target.value)}
                    placeholder="Ghi chú xác minh (VD: nhân viên đi công tác, đã đối chiếu bằng chứng hợp lệ)..."
                    className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border focus:outline-none focus:border-brand-blue"
                  />
                </div>

                <div>
                  <label htmlFor="anomaly-internal-note" className="block text-xs font-semibold text-slate-700 mb-1">
                    Ghi chú nội bộ HR / Quản lý <span className="text-[10.5px] font-normal text-slate-500">(Nhân viên không nhìn thấy)</span>
                  </label>
                  <textarea
                    id="anomaly-internal-note"
                    rows={2}
                    value={internalNote}
                    onChange={(e) => setInternalNote(e.target.value)}
                    placeholder="Ghi chú kiểm tra nội bộ..."
                    className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border bg-slate-50/60 focus:outline-none focus:border-brand-blue"
                  />
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void handleReview({ workflow_status: selectedWorkflow })}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-navy text-white text-xs font-semibold hover:bg-slate-800 disabled:opacity-50"
                  >
                    <ShieldCheck className="w-3.5 h-3.5" /> Lưu trạng thái xem xét
                  </button>

                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => void handleReview({ review_status: 'dismissed' })}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-brand-border text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                    >
                      <EyeOff className="w-3.5 h-3.5" /> Bỏ qua cảnh báo
                    </button>
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => void handleReview({ review_status: 'confirmed' })}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-brand-green text-white text-xs font-semibold hover:bg-emerald-800 disabled:opacity-50"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" /> Xác nhận cần xử lý
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              selected.review_note && (
                <div className="pt-3 border-t border-brand-border text-xs">
                  <p className="font-semibold text-slate-700 mb-1">Kết luận xem xét</p>
                  <p className="rounded-lg border border-brand-border bg-slate-50 px-3 py-2 text-slate-700">
                    {selected.review_note}
                  </p>
                </div>
              )
            )}

            {/* 7. Inline Review Audit History (HR / Manager / Exec) */}
            {inlineAudit.length > 0 && (
              <section className="pt-3 border-t border-brand-border space-y-2 text-xs">
                <h4 className="font-bold text-slate-800 flex items-center gap-1.5">
                  <ScrollText className="w-3.5 h-3.5 text-slate-500" />
                  <span>Lịch sử xem xét cảnh báo ({inlineAudit.length})</span>
                </h4>
                <div className="space-y-1.5 max-h-40 overflow-y-auto">
                  {inlineAudit.map((entry) => (
                    <div
                      key={entry.audit_id}
                      className="rounded-lg border border-brand-border/80 bg-slate-50/70 px-3 py-2 text-[11px] flex flex-wrap items-center justify-between gap-2"
                    >
                      <div>
                        <span className="font-semibold text-slate-800">{entry.actor_name}</span>{' '}
                        <span className="text-slate-600">
                          · {AUDIT_ACTION_VN[entry.action] ?? entry.action}
                        </span>
                        {entry.new_status && (
                          <span className="text-brand-blue font-semibold">
                            {' '}
                            ({entry.previous_status ?? '—'} → {entry.new_status})
                          </span>
                        )}
                        {entry.note && <p className="text-slate-600 mt-0.5">{entry.note}</p>}
                      </div>
                      <span className="font-mono text-[10px] text-slate-400">{entry.created_at}</span>
                    </div>
                  ))}
                </div>
              </section>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

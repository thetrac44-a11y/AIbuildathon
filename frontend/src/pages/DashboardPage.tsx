import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  PieChart,
  Pie,
  Cell,
  Legend,
} from 'recharts';
import {
  Users,
  Clock,
  AlertTriangle,
  CalendarDays,
  RefreshCw,
  CheckCircle2,
  Sparkles,
  ArrowRight,
  Building2,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { hasAnyPermission, hasPermission } from '../config/navigation';
import { apiFetch, ApiError } from '../lib/api';
import { formatPeriodLabel } from '../utils/periods';
import { KpiCard } from '../components/ui/KpiCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { EmptyState } from '../components/ui/EmptyState';
import { Card, PageHeader, SectionHeader } from '../components/ui/Card';
import { Button } from '../components/ui/Button';

interface DashboardSummary {
  period: string;
  role: string;
  kpis: {
    total_employees: number;
    total_work_hours: number;
    present_days: number;
    on_time_days: number;
    on_time_rate: number;
    late_days: number;
    late_rate: number;
    leave_days: number;
    absent_days: number;
    missing_punch_days: number;
    pending_leaves: number;
    pending_leaves_in_period?: number;
    executive_pending_leaves?: number;
    open_anomalies: number;
    high_anomalies: number;
    remaining_annual_leave: number;
  };
  status_distribution: { name: string; value: number }[];
  department_chart: {
    department_id: string;
    department_name: string;
    employee_count: number;
    present_days: number;
    late_days: number;
    leave_days: number;
    absent_days?: number;
    leave_rate: number;
    late_rate: number;
    open_anomalies?: number;
    total_anomalies?: number;
  }[];
  monthly_trend?: {
    period: string;
    present_days: number;
    late_days: number;
    leave_days: number;
    absent_days: number;
    late_rate: number;
    on_time_rate: number;
    leave_rate: number;
  }[];
  top_alerts: {
    anomaly_id: number;
    employee_id: string | null;
    full_name: string | null;
    department_name: string | null;
    scope_type: string;
    rule_code: string;
    anomaly_type: string;
    severity: 'high' | 'medium' | 'low';
    review_status: string;
  }[];
  calendar_days: {
    work_date: string;
    status: string;
    is_late: number;
    late_minutes: number;
    work_hours: number;
    check_in: string | null;
    check_out: string | null;
  }[];
}

const PIE_COLORS = ['#16A34A', '#D97706', '#0284C7', '#DC2626'];

const SEVERITY_LABEL: Record<string, string> = {
  high: 'Cao',
  medium: 'Trung bình',
  low: 'Thấp',
};

const ANOMALY_TYPE_LABEL: Record<string, string> = {
  late_repeated: 'Đi muộn lặp lại',
  missing_punch: 'Thiếu chấm công vào/ra',
  low_hours: 'Thiếu giờ công',
  leave_near_holiday: 'Nghỉ phép gần ngày lễ',
  leave_cluster: 'Nghỉ phép tập trung theo phòng',
  identical_punch: 'Giờ chấm công trùng lặp bất thường',
  weekend_punch: 'Chấm công cuối tuần / ngày lễ',
  leave_over_balance: 'Nghỉ vượt quỹ phép năm',
};

const CHART_TOOLTIP_STYLE: React.CSSProperties = {
  backgroundColor: '#FFFFFF',
  border: '1px solid #E2E8F0',
  borderRadius: '10px',
  boxShadow: '0 8px 20px rgba(15, 23, 42, 0.08)',
  fontSize: '12px',
  color: '#0F172A',
};

export const DashboardPage: React.FC = () => {
  const { user, selectedPeriod } = useAuth();
  const navigate = useNavigate();
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [departments, setDepartments] = useState<{ department_id: string; name: string }[]>([]);
  const [selectedDept, setSelectedDept] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const canFilterDepartments = hasPermission(user, 'dashboard.all');
  const isExecutive = hasPermission(user, 'dashboard.executive');
  const canUseAi = hasAnyPermission(user, ['ai.ask.self', 'ai.ask.department', 'ai.ask.all', 'ai.strategy']);

  useEffect(() => {
    if (canFilterDepartments) {
      apiFetch<{ items: { department_id: string; name: string }[] }>('/departments')
        .then((res) => setDepartments(res.items))
        .catch(() => {});
    }
  }, [canFilterDepartments]);

  const fetchSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ period: selectedPeriod });
      if (canFilterDepartments && selectedDept) {
        qs.set('department_id', selectedDept);
      }
      const res = await apiFetch<DashboardSummary>(`/dashboard/summary?${qs.toString()}`);
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải dữ liệu tổng quan.');
    } finally {
      setLoading(false);
    }
  }, [selectedPeriod, selectedDept, canFilterDepartments]);

  useEffect(() => {
    fetchSummary();
  }, [fetchSummary]);

  if (loading && !data) {
    return <LoadingSkeleton rows={5} />;
  }
  if (error) {
    return <ErrorState message={error} onRetry={fetchSummary} />;
  }
  if (!data || !user) return null;

  const k = data.kpis;
  const isEmployee = user.role === 'employee';
  const periodLabel = formatPeriodLabel(selectedPeriod);
  const totalStatusCount = data.status_distribution.reduce((acc, s) => acc + (s.value || 0), 0);

  return (
    <div className="space-y-6">
      {/* A. Contextual Greeting & Scope Header */}
      <PageHeader
        title={`Xin chào, ${user.full_name}`}
        subtitle={
          isEmployee
            ? `Tổng quan chấm công cá nhân (${user.employee_id}) · ${periodLabel}`
            : isExecutive
              ? `Tổng quan điều hành chấm công & nhân sự toàn công ty · ${periodLabel}`
              : user.role === 'manager'
                ? `Tổng quan phòng ${user.department_name} · ${periodLabel}`
                : `Tổng quan Chấm công & Nhân sự Toàn công ty · ${periodLabel}`
        }
        badge={<StatusBadge label={periodLabel} variant="info" showDot={false} />}
        actions={
          <>
            {user.role === 'hr' && <button className="rounded-lg border px-3 py-2 text-sm" onClick={() => navigate('/timesheets?period='+selectedPeriod)}>Đối chiếu và xác nhận công</button>}
            {canFilterDepartments && (
              <div className="relative flex items-center">
                <Building2 className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 pointer-events-none" />
                <select
                  aria-label="Lọc theo phòng ban"
                  value={selectedDept}
                  onChange={(e) => setSelectedDept(e.target.value)}
                  className="h-9 pl-8 pr-3 rounded-control border border-brand-border bg-slate-50/70 text-xs font-medium text-slate-700 hover:border-slate-300 focus:bg-white focus:outline-none focus:border-brand-blue"
                >
                  <option value="">Tất cả phòng ban</option>
                  {departments.map((d) => (
                    <option key={d.department_id} value={d.department_id}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <Button
              variant="secondary"
              size="md"
              onClick={fetchSummary}
              disabled={loading}
              leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
            >
              Làm mới
            </Button>
          </>
        }
      />

      {/* B. Primary 4 KPI Cards (Zero orphan cards across all breakpoints) */}
      {isEmployee ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          <KpiCard
            title="Tổng giờ công"
            value={`${k.total_work_hours} giờ`}
            subtitle={`Kỳ ${selectedPeriod}`}
            tooltip="Tổng số giờ làm việc thực tế (đã trừ 1h nghỉ trưa)"
            tone="blue"
            icon={<Clock className="w-4 h-4" />}
            onClick={() => navigate('/attendance')}
          />
          <KpiCard
            title="Ngày đi làm"
            value={`${k.present_days} ngày`}
            subtitle={`Đúng giờ: ${k.on_time_days} ngày`}
            tooltip="Số ngày có trạng thái present trong kỳ"
            tone="green"
            icon={<CheckCircle2 className="w-4 h-4" />}
            onClick={() => navigate('/attendance')}
          />
          <KpiCard
            title="Số lần đi muộn"
            value={`${k.late_days} lần`}
            subtitle={`Tỷ lệ: ${k.late_rate}% (>5 phút)`}
            tooltip="Vào sau 08:35:00 mới tính đi muộn"
            tone="amber"
            icon={<AlertTriangle className="w-4 h-4" />}
            onClick={() => navigate('/attendance')}
          />
          <KpiCard
            title="Phép năm còn lại"
            value={`${k.remaining_annual_leave} ngày`}
            subtitle={`Đơn chờ duyệt: ${k.pending_leaves}`}
            tooltip="Quỹ phép năm trừ các đơn phép năm đã duyệt"
            tone="teal"
            icon={<CalendarDays className="w-4 h-4" />}
            onClick={() => navigate('/leaves')}
          />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <KpiCard
              title={user.role === 'manager' ? 'Nhân sự trong phòng' : 'Tổng nhân viên'}
              value={k.total_employees}
              subtitle={
                user.role === 'manager'
                  ? `Phòng ${user.department_name}`
                  : `${data.department_chart.length} phòng ban hoạt động`
              }
              tooltip="Số nhân viên đang hoạt động trong phạm vi"
              tone="blue"
              icon={<Users className="w-4 h-4" />}
              onClick={() => navigate(isExecutive ? '/executive/departments' : '/admin/employees')}
            />
            <KpiCard
              title="Tỷ lệ đúng giờ"
              value={`${k.on_time_rate}%`}
              subtitle={`Tổng giờ công: ${k.total_work_hours.toLocaleString('vi-VN')}h`}
              tooltip="Tỷ lệ ngày chấm công đúng giờ và tổng giờ làm việc thực tế trong kỳ"
              tone="green"
              icon={<CheckCircle2 className="w-4 h-4" />}
              onClick={() => navigate(isExecutive ? '/reports' : '/attendance')}
            />
            <KpiCard
              title="Tỷ lệ đi muộn"
              value={`${k.late_rate}%`}
              subtitle={`${k.late_days} lượt · ${k.absent_days} ngày vắng`}
              tooltip="Số lượt đi muộn (>5 phút) / Tổng ngày đi làm"
              tone="amber"
              icon={<Clock className="w-4 h-4" />}
              onClick={() => navigate(isExecutive ? '/executive/departments' : '/attendance')}
            />
            <KpiCard
              title="Cảnh báo bất thường mở"
              value={k.open_anomalies}
              subtitle={`${k.high_anomalies} mức cao · kỳ ${selectedPeriod}`}
              tooltip="Cảnh báo bất thường R1–R8 đang ở trạng thái Mở trong kỳ đã chọn"
              tone="red"
              icon={<AlertTriangle className="w-4 h-4" />}
              onClick={() => navigate('/anomalies')}
            />
          </div>

          {/* Balanced Secondary Action Strip: Pending Leave Queue + HR AI Copilot Shortcut */}
          <div className={`grid grid-cols-1 ${canUseAi ? 'md:grid-cols-2' : ''} gap-4`}>
            <Card
              padding="sm"
              className="flex items-center justify-between gap-4 hover:border-brand-blue/40 transition-colors cursor-pointer"
              onClick={() => navigate('/leaves')}
            >
              <div className="flex items-center gap-3.5 min-w-0">
                <div className="w-10 h-10 rounded-xl bg-amber-50 border border-amber-100 text-brand-amber flex items-center justify-center shrink-0">
                  <CalendarDays className="w-5 h-5" />
                </div>
                <div className="min-w-0">
                  <p className="text-xs font-semibold text-slate-900">
                    {isExecutive ? 'Đơn cần BGĐ phê duyệt' : 'Đơn nghỉ phép chờ duyệt'}
                  </p>
                  <p className="text-[11px] text-slate-500 mt-0.5 truncate">
                    {isExecutive
                      ? `Tổng đơn chờ duyệt công ty: ${k.pending_leaves}`
                      : `Trong kỳ ${selectedPeriod}: ${k.pending_leaves_in_period ?? 0} đơn`}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-3 shrink-0">
                <span className="text-2xl font-bold text-slate-900 tabular-nums">
                  {isExecutive ? (k.executive_pending_leaves ?? 0) : k.pending_leaves}
                </span>
                <span className="inline-flex items-center gap-1 text-xs font-semibold text-brand-blue">
                  Xem <ArrowRight className="w-3.5 h-3.5" />
                </span>
              </div>
            </Card>

            {canUseAi && (
              <Card
                padding="sm"
                className="flex items-center justify-between gap-4 border-cyan-200/80 bg-cyan-50/30 hover:border-brand-cyan transition-colors cursor-pointer"
                onClick={() => navigate('/assistant')}
              >
                <div className="flex items-center gap-3.5 min-w-0">
                  <div className="w-10 h-10 rounded-xl bg-cyan-100/80 border border-cyan-200 text-cyan-700 flex items-center justify-center shrink-0">
                    <Sparkles className="w-5 h-5" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="text-xs font-semibold text-slate-900">HR AI Assistant</p>
                      <StatusBadge label="AI Copilot" variant="ai" showDot={false} />
                    </div>
                    <p className="text-[11px] text-slate-600 mt-0.5 truncate">
                      Tra cứu chính sách nhân sự RAG &amp; phân tích chấm công theo quyền hạn.
                    </p>
                  </div>
                </div>
                <span className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-white border border-cyan-200 text-xs font-semibold text-cyan-800 shrink-0">
                  Hỏi AI <ArrowRight className="w-3.5 h-3.5" />
                </span>
              </Card>
            )}
          </div>
        </>
      )}

      {/* C. Analytics Section */}
      {isEmployee ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <Card className="lg:col-span-2">
            <SectionHeader
              title={`Lịch chấm công trong tháng (${periodLabel})`}
              subtitle="Chi tiết từng ngày làm việc từ dữ liệu chấm công gốc"
              className="mb-4"
            />
            {data.calendar_days.length === 0 ? (
              <EmptyState
                title="Không có dữ liệu chấm công trong tháng này"
                description="Chọn kỳ tháng trước trong bộ lọc phía trên để xem lịch sử chấm công."
              />
            ) : (
              <>
                <div className="grid grid-cols-4 sm:grid-cols-7 gap-2">
                  {data.calendar_days.map((day) => {
                    const dayNum = day.work_date.slice(-2);
                    const isMissingPunch =
                      day.status === 'present' && (!day.check_in || !day.check_out);
                    let badgeCls = 'bg-emerald-50 border-emerald-200 text-emerald-700';
                    let label = `${day.work_hours}h`;
                    if (day.status === 'on_leave') {
                      badgeCls = 'bg-sky-50 border-sky-200 text-sky-700';
                      label = 'Phép';
                    } else if (day.status === 'holiday') {
                      badgeCls = 'bg-slate-100 border-slate-200 text-slate-600';
                      label = 'Lễ';
                    } else if (day.status === 'absent') {
                      badgeCls = 'bg-red-50 border-red-200 text-red-700';
                      label = 'Vắng';
                    } else if (isMissingPunch) {
                      badgeCls = 'bg-purple-50 border-purple-200 text-purple-800';
                      label = 'Thiếu CC';
                    } else if (day.is_late === 1) {
                      badgeCls = 'bg-amber-50 border-amber-200 text-amber-800';
                      label = `+${day.late_minutes}p`;
                    }
                    return (
                      <div
                        key={day.work_date}
                        title={`${day.work_date}: ${day.check_in || 'Thiếu giờ vào'} → ${day.check_out || 'Thiếu giờ ra'}`}
                        className={`rounded-xl border p-2 text-center tabular-nums ${badgeCls}`}
                      >
                        <p className="text-xs font-bold">{dayNum}</p>
                        <p className="text-[10px] font-semibold mt-0.5">{label}</p>
                      </div>
                    );
                  })}
                </div>
                <div className="mt-4 pt-3 border-t border-brand-border flex flex-wrap items-center gap-3 text-[11px] text-slate-600">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-sm bg-emerald-100 border border-emerald-300" />
                    Đúng giờ
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-sm bg-amber-100 border border-amber-300" />
                    Đi muộn (&gt;5p)
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-sm bg-purple-100 border border-purple-300" />
                    Thiếu CC (thiếu giờ vào/ra)
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-sm bg-sky-100 border border-sky-300" />
                    Nghỉ phép
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-sm bg-red-100 border border-red-300" />
                    Vắng mặt
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-sm bg-slate-200 border border-slate-300" />
                    Ngày lễ
                  </span>
                </div>
              </>
            )}
          </Card>

          <div className="space-y-4">
            <Card className="space-y-3">
              <SectionHeader title="Thông tin nhanh" />
              <dl className="space-y-2.5 text-xs">
                <div className="flex justify-between py-2 border-b border-slate-100">
                  <dt className="text-slate-500">Quản lý trực tiếp</dt>
                  <dd className="font-semibold text-slate-900">{user.manager_name || 'Ban Giám đốc'}</dd>
                </div>
                <div className="flex justify-between py-2 border-b border-slate-100">
                  <dt className="text-slate-500">Phòng ban</dt>
                  <dd className="font-semibold text-slate-900">{user.department_name}</dd>
                </div>
                <div className="flex justify-between py-2 border-b border-slate-100">
                  <dt className="text-slate-500">Trạng thái tài khoản</dt>
                  <dd>
                    <StatusBadge label="Hoạt động" variant="approved" />
                  </dd>
                </div>
                <div className="flex justify-between py-2">
                  <dt className="text-slate-500">Cảnh báo cá nhân mở</dt>
                  <dd className="font-bold text-brand-amber tabular-nums">{k.open_anomalies}</dd>
                </div>
              </dl>
            </Card>

            {canUseAi && (
              <Card
                padding="sm"
                className="border-cyan-200/80 bg-cyan-50/35 cursor-pointer hover:border-brand-cyan transition-colors"
                onClick={() => navigate('/assistant')}
              >
                <div className="flex items-start gap-3">
                  <div className="w-9 h-9 rounded-lg bg-cyan-100 text-cyan-700 flex items-center justify-center shrink-0">
                    <Sparkles className="w-4 h-4" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs font-semibold text-slate-900">Hỏi đáp Trợ lý HR AI</p>
                    <p className="text-[11px] text-slate-600 mt-0.5 leading-relaxed">
                      Tra cứu nhanh nội quy chấm công, phép năm và dữ liệu cá nhân.
                    </p>
                    <span className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-cyan-800">
                      Bắt đầu hỏi <ArrowRight className="w-3.5 h-3.5" />
                    </span>
                  </div>
                </div>
              </Card>
            )}
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <Card className="lg:col-span-2">
            <SectionHeader
              title="Tỷ lệ đi muộn (%) theo phòng ban"
              subtitle={`So sánh giữa các phòng ban trong ${periodLabel}`}
              className="mb-4"
            />
            {data.department_chart.length === 0 ? (
              <EmptyState
                title="Chưa có dữ liệu phòng ban trong kỳ này"
                description="Chọn kỳ tháng trước để xem biểu đồ so sánh tỷ lệ đi muộn."
              />
            ) : (
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.department_chart} margin={{ top: 8, right: 8, left: -12, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                    <XAxis
                      dataKey="department_name"
                      tick={{ fontSize: 11, fill: '#64748B' }}
                      axisLine={{ stroke: '#E2E8F0' }}
                      tickLine={false}
                    />
                    <YAxis
                      tick={{ fontSize: 11, fill: '#64748B' }}
                      unit="%"
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                    <Bar
                      dataKey="late_rate"
                      name="Tỷ lệ đi muộn (%)"
                      fill="#2563EB"
                      radius={[6, 6, 0, 0]}
                      maxBarSize={44}
                    />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </Card>

          <Card>
            <SectionHeader
              title="Phân bố trạng thái chấm công"
              subtitle={periodLabel}
              className="mb-3"
            />
            {totalStatusCount === 0 ? (
              <EmptyState
                title="Chưa có dữ liệu phân bố"
                description="Tháng này chưa ghi nhận bản ghi chấm công."
              />
            ) : (
              <>
                <div className="h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={data.status_distribution}
                        dataKey="value"
                        nameKey="name"
                        cx="50%"
                        cy="50%"
                        innerRadius={50}
                        outerRadius={76}
                        paddingAngle={2}
                      >
                        {data.status_distribution.map((_, idx) => (
                          <Cell key={idx} fill={PIE_COLORS[idx % PIE_COLORS.length]} />
                        ))}
                      </Pie>
                      <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
                <div className="grid grid-cols-2 gap-x-3 gap-y-2 text-xs mt-2 pt-3 border-t border-slate-100">
                  {data.status_distribution.map((s, idx) => (
                    <div key={s.name} className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 text-slate-600 truncate">
                        <span
                          className="w-2.5 h-2.5 rounded-full shrink-0"
                          style={{ backgroundColor: PIE_COLORS[idx % PIE_COLORS.length] }}
                        />
                        <span className="truncate">{s.name}</span>
                      </span>
                      <span className="font-semibold text-slate-900 tabular-nums">{s.value}</span>
                    </div>
                  ))}
                </div>
              </>
            )}
          </Card>
        </div>
      )}

      {/* Multi-Month Attendance Trend */}
      {!isEmployee && data.monthly_trend && data.monthly_trend.length > 1 && (
        <Card>
          <SectionHeader
            title="Xu hướng chấm công theo tháng"
            subtitle="So sánh tỷ lệ đi muộn (%) và tỷ lệ nghỉ phép (%) qua các kỳ"
            actions={
              isExecutive ? (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => navigate('/executive/departments')}
                  rightIcon={<ArrowRight className="w-3.5 h-3.5" />}
                >
                  Phân tích chi tiết phòng ban
                </Button>
              ) : undefined
            }
            className="mb-4"
          />
          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.monthly_trend} margin={{ top: 8, right: 8, left: -12, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                <XAxis
                  dataKey="period"
                  tick={{ fontSize: 11, fill: '#64748B' }}
                  axisLine={{ stroke: '#E2E8F0' }}
                  tickLine={false}
                />
                <YAxis
                  tick={{ fontSize: 11, fill: '#64748B' }}
                  unit="%"
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                <Legend wrapperStyle={{ fontSize: '12px' }} />
                <Bar
                  dataKey="late_rate"
                  name="Tỷ lệ đi muộn (%)"
                  fill="#2563EB"
                  radius={[5, 5, 0, 0]}
                  maxBarSize={32}
                />
                <Bar
                  dataKey="leave_rate"
                  name="Tỷ lệ nghỉ phép (%)"
                  fill="#06B6D4"
                  radius={[5, 5, 0, 0]}
                  maxBarSize={32}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
      )}

      {/* E. Anomaly Overview Card */}
      <Card>
        <SectionHeader
          title="Cảnh báo nổi bật cần xem xét"
          subtitle="Bất thường R1–R8 đang mở cần HR/Manager rà soát"
          actions={
            <Button
              variant="ghost"
              size="sm"
              onClick={() => navigate('/anomalies')}
              rightIcon={<ArrowRight className="w-3.5 h-3.5" />}
            >
              Xem tất cả
            </Button>
          }
          className="mb-3"
        />
        {data.top_alerts.length === 0 ? (
          <EmptyState
            title="Không có cảnh báo đang mở trong kỳ này"
            description="Tất cả cảnh báo trong phạm vi đã được xử lý hoặc chưa phát sinh bất thường."
          />
        ) : (
          <div className="divide-y divide-slate-100">
            {data.top_alerts.map((al) => (
              <div
                key={al.anomaly_id}
                role="button"
                tabIndex={0}
                onClick={() => navigate(`/anomalies/${al.anomaly_id}`)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    navigate(`/anomalies/${al.anomaly_id}`);
                  }
                }}
                className="py-3 px-2.5 -mx-2.5 flex items-center justify-between gap-3 cursor-pointer hover:bg-slate-50 rounded-lg transition-colors"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <StatusBadge label={al.rule_code} variant="info" showDot={false} />
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-slate-900 truncate">
                      {al.scope_type === 'department'
                        ? `Cấp phòng: ${al.department_name}`
                        : `${al.employee_id} · ${al.full_name}`}
                    </p>
                    <p className="text-[11px] text-slate-500 truncate">
                      {ANOMALY_TYPE_LABEL[al.anomaly_type] || al.anomaly_type}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <StatusBadge
                    label={SEVERITY_LABEL[al.severity] ?? al.severity}
                    variant={al.severity}
                  />
                  <ArrowRight className="w-3.5 h-3.5 text-slate-400 hidden sm:block" />
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
};

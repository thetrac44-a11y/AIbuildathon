import React from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, Clock, ScrollText } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { hasAnyPermission } from '../../config/navigation';

interface AttendanceReviewTabsProps {
  activeTab: 'attendance' | 'anomalies' | 'audit';
}

export const AttendanceReviewTabs: React.FC<AttendanceReviewTabsProps> = ({ activeTab }) => {
  const { user } = useAuth();
  const canViewAttendance = hasAnyPermission(user, [
    'attendance.read.self',
    'attendance.read.department',
    'attendance.read.all',
    'attendance.face_checkin',
  ]);
  const canViewAnomalies = hasAnyPermission(user, [
    'anomaly.read.self',
    'anomaly.read.department',
    'anomaly.read.all',
  ]);
  const canViewReviewAudit =
    user?.role !== 'employee' &&
    hasAnyPermission(user, ['anomaly.review', 'audit.read', 'audit.read.business', 'anomaly.read.all']);

  const tabClass = (isActive: boolean) =>
    `inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold transition-all ${
      isActive
        ? 'bg-brand-navy text-white shadow-xs'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
    }`;

  return (
    <nav
      aria-label="Điều hướng Bằng chứng và Xem xét Chấm công"
      className="inline-flex flex-wrap items-center gap-1 rounded-card border border-brand-border bg-white p-1.5 shadow-card"
    >
      {canViewAttendance && (
        <Link to="/attendance" className={tabClass(activeTab === 'attendance')}>
          <Clock className="w-3.5 h-3.5" />
          <span>Lịch sử chấm công</span>
        </Link>
      )}
      {canViewAnomalies && (
        <Link to="/anomalies" className={tabClass(activeTab === 'anomalies')}>
          <AlertTriangle className="w-3.5 h-3.5" />
          <span>Xem xét bất thường (R1–R8)</span>
        </Link>
      )}
      {canViewReviewAudit && (
        <Link to="/attendance/audit" className={tabClass(activeTab === 'audit')}>
          <ScrollText className="w-3.5 h-3.5" />
          <span>Lịch sử kiểm toán</span>
        </Link>
      )}
    </nav>
  );
};

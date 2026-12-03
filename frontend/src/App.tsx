import React, { Component, Suspense, lazy } from 'react';
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { RefreshCw, ShieldAlert } from 'lucide-react';
import { AuthProvider, useAuth } from './context/AuthContext';
import { getDefaultHomePath, hasAnyPermission, hasPermission } from './config/navigation';
import { AppShell } from './components/layout/AppShell';
import { RouteGuard } from './components/layout/RouteGuard';
import { LoadingSkeleton } from './components/ui/LoadingSkeleton';
import { LoginPage } from './pages/LoginPage';
import { AuthCallbackPage } from './pages/AuthCallbackPage';
import { AcceptInvitationPage } from './pages/AcceptInvitationPage';
import { SetPasswordPage } from './pages/SetPasswordPage';
import { ForgotPasswordPage } from './pages/ForgotPasswordPage';
import { ResetPasswordPage } from './pages/ResetPasswordPage';

function isDynamicImportError(err: unknown): boolean {
  const msg = err instanceof Error ? err.message : String(err ?? '');
  return (
    msg.includes('Failed to fetch dynamically imported module') ||
    msg.includes('Importing a module script failed') ||
    msg.includes('Outdated Optimize Dep') ||
    msg.includes('error loading dynamically imported module')
  );
}

/**
 * Keeps React.lazy code-splitting intact while transparently retrying once on
 * stale Vite dev pre-bundle / post-deploy chunk hash mismatches.
 */
function lazyWithRetry<T extends React.ComponentType<any>>(
  importer: () => Promise<{ default: T }>,
  moduleName: string
) {
  return lazy(async () => {
    try {
      const mod = await importer();
      try {
        sessionStorage.removeItem(`chunk_retry_${moduleName}`);
      } catch {
        // Ignore storage restrictions
      }
      return mod;
    } catch (firstErr) {
      if (isDynamicImportError(firstErr)) {
        try {
          return await importer();
        } catch (secondErr) {
          const retryKey = `chunk_retry_${moduleName}`;
          const alreadyReloaded = (() => {
            try {
              return sessionStorage.getItem(retryKey) === '1';
            } catch {
              return true;
            }
          })();
          if (!alreadyReloaded && typeof window !== 'undefined') {
            try {
              sessionStorage.setItem(retryKey, '1');
            } catch {
              // Ignore storage restrictions
            }
            window.location.reload();
            return new Promise<{ default: T }>(() => {});
          }
          throw secondErr;
        }
      }
      throw firstErr;
    }
  });
}

interface RouteErrorBoundaryState {
  hasError: boolean;
  message: string;
}

class RouteErrorBoundary extends Component<
  { pathname: string; children: React.ReactNode },
  RouteErrorBoundaryState
> {
  state: RouteErrorBoundaryState = { hasError: false, message: '' };

  static getDerivedStateFromError(error: Error): RouteErrorBoundaryState {
    return {
      hasError: true,
      message: error?.message || 'Không thể tải mô-đun trang hiện tại.',
    };
  }

  componentDidUpdate(prevProps: { pathname: string }) {
    if (prevProps.pathname !== this.props.pathname && this.state.hasError) {
      this.setState({ hasError: false, message: '' });
    }
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="rounded-card border border-red-200 bg-white p-8 text-center max-w-lg mx-auto my-8 shadow-card"
        >
          <div className="w-12 h-12 rounded-full bg-red-50 text-brand-red flex items-center justify-center mx-auto mb-3">
            <ShieldAlert className="w-6 h-6" />
          </div>
          <h2 className="text-base font-bold text-slate-900">Không thể tải trang này</h2>
          <p className="mt-2 text-xs text-slate-600 leading-relaxed">{this.state.message}</p>
          <div className="mt-5 flex items-center justify-center gap-2.5">
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="inline-flex items-center gap-1.5 h-9 px-4 rounded-control bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700 transition-colors"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Tải lại trang
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

const DashboardPage = lazyWithRetry(() => import('./pages/DashboardPage').then((m) => ({ default: m.DashboardPage })), 'DashboardPage');
const TimesheetsPage = lazyWithRetry(() => import('./pages/TimesheetsPage').then(m => ({default: m.TimesheetsPage})), 'TimesheetsPage');
const AttendancePage = lazyWithRetry(() => import('./pages/AttendancePage').then((m) => ({ default: m.AttendancePage })), 'AttendancePage');
const AttendanceReviewAuditPage = lazyWithRetry(
  () => import('./pages/AttendanceReviewAuditPage').then((m) => ({ default: m.AttendanceReviewAuditPage })),
  'AttendanceReviewAuditPage'
);
const LeavesPage = lazyWithRetry(() => import('./pages/LeavesPage').then((m) => ({ default: m.LeavesPage })), 'LeavesPage');
const AnomaliesPage = lazyWithRetry(() => import('./pages/AnomaliesPage').then((m) => ({ default: m.AnomaliesPage })), 'AnomaliesPage');
const AssistantPage = lazyWithRetry(() => import('./pages/AssistantPage').then((m) => ({ default: m.AssistantPage })), 'AssistantPage');
const ReportsPage = lazyWithRetry(() => import('./pages/ReportsPage').then((m) => ({ default: m.ReportsPage })), 'ReportsPage');
const ProfilePage = lazyWithRetry(() => import('./pages/ProfilePage').then((m) => ({ default: m.ProfilePage })), 'ProfilePage');
const ImportPage = lazyWithRetry(() => import('./pages/ImportPage').then((m) => ({ default: m.ImportPage })), 'ImportPage');
const EmployeesPage = lazyWithRetry(() => import('./pages/EmployeesPage').then((m) => ({ default: m.EmployeesPage })), 'EmployeesPage');
const AccountsPage = lazyWithRetry(() => import('./pages/AccountsPage').then((m) => ({ default: m.AccountsPage })), 'AccountsPage');
const AccountMigrationPage = lazyWithRetry(
  () => import('./pages/AccountMigrationPage').then((m) => ({ default: m.AccountMigrationPage })),
  'AccountMigrationPage'
);
const DepartmentAnalyticsPage = lazyWithRetry(
  () => import('./pages/DepartmentAnalyticsPage').then((m) => ({ default: m.DepartmentAnalyticsPage })),
  'DepartmentAnalyticsPage'
);
const SystemDashboardPage = lazyWithRetry(
  () => import('./pages/SystemDashboardPage').then((m) => ({ default: m.SystemDashboardPage })),
  'SystemDashboardPage'
);
const RbacManagementPage = lazyWithRetry(
  () => import('./pages/RbacManagementPage').then((m) => ({ default: m.RbacManagementPage })),
  'RbacManagementPage'
);
const AuditLogsPage = lazyWithRetry(() => import('./pages/AuditLogsPage').then((m) => ({ default: m.AuditLogsPage })), 'AuditLogsPage');
const RagKnowledgePage = lazyWithRetry(() => import('./pages/RagKnowledgePage').then((m) => ({ default: m.RagKnowledgePage })), 'RagKnowledgePage');
const SystemConfigPage = lazyWithRetry(() => import('./pages/SystemConfigPage').then((m) => ({ default: m.SystemConfigPage })), 'SystemConfigPage');
const KioskDevicesPage = lazyWithRetry(() => import('./pages/KioskDevicesPage').then((m) => ({ default: m.KioskDevicesPage })), 'KioskDevicesPage');
const FaceManagementPage = lazyWithRetry(() => import('./pages/FaceManagementPage').then((m) => ({ default: m.FaceManagementPage })), 'FaceManagementPage');

const PUBLIC_AUTH_PATHS = new Set([
  '/auth/callback',
  '/accept-invitation',
  '/set-password',
  '/forgot-password',
  '/reset-password',
]);

export const AppRoutes: React.FC = () => {
  const { user, isLoadingAuth } = useAuth();
  const location = useLocation();

  if (PUBLIC_AUTH_PATHS.has(location.pathname)) {
    return (
      <Routes>
        <Route path="/auth/callback" element={<AuthCallbackPage />} />
        <Route path="/accept-invitation" element={<AcceptInvitationPage />} />
        <Route path="/set-password" element={<SetPasswordPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
      </Routes>
    );
  }

  if (isLoadingAuth) {
    return (
      <div className="min-h-screen bg-brand-bg flex items-center justify-center p-6">
        <div className="w-full max-w-md">
          <LoadingSkeleton rows={4} />
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="*" element={<LoginPage />} />
      </Routes>
    );
  }

  if (user.must_change_password && location.pathname !== '/profile') {
    return <Navigate to="/set-password" replace />;
  }

  const defaultHome = getDefaultHomePath(user);
  const canManageMigration = hasPermission(user, 'account.manage');

  return (
    <AppShell>
      <RouteErrorBoundary pathname={location.pathname}>
        <Suspense fallback={<LoadingSkeleton rows={5} />}>
          <Routes>
          <Route path="/" element={<Navigate to={defaultHome} replace />} />
          <Route path="/timesheets" element={<TimesheetsPage />} />
          <Route path="/login" element={<Navigate to={defaultHome} replace />} />
          <Route
            path="/dashboard"
            element={
              <RouteGuard screenId="dashboard">
                <DashboardPage />
              </RouteGuard>
            }
          />
          <Route
            path="/executive/departments"
            element={
              <RouteGuard screenId="department_analytics">
                <DepartmentAnalyticsPage />
              </RouteGuard>
            }
          />
          <Route
            path="/attendance"
            element={
              <RouteGuard screenId="attendance">
                <AttendancePage />
              </RouteGuard>
            }
          />
          <Route
            path="/attendance/audit"
            element={
              hasAnyPermission(user, ['anomaly.review', 'audit.read', 'audit.read.business', 'anomaly.read.all']) &&
              user.role !== 'employee' ? (
                <AttendanceReviewAuditPage />
              ) : (
                <Navigate to={defaultHome} replace />
              )
            }
          />
          <Route
            path="/leaves"
            element={
              <RouteGuard screenId="leaves">
                <LeavesPage />
              </RouteGuard>
            }
          />
          <Route
            path="/anomalies"
            element={
              <RouteGuard screenId="anomalies">
                <AnomaliesPage />
              </RouteGuard>
            }
          />
          <Route
            path="/anomalies/:anomalyId"
            element={
              <RouteGuard screenId="anomalies">
                <AnomaliesPage />
              </RouteGuard>
            }
          />
          <Route
            path="/assistant"
            element={
              <RouteGuard screenId="assistant">
                <AssistantPage />
              </RouteGuard>
            }
          />
          <Route
            path="/reports"
            element={
              <RouteGuard screenId="reports">
                <ReportsPage />
              </RouteGuard>
            }
          />
          <Route
            path="/profile"
            element={
              <RouteGuard screenId="profile">
                <ProfilePage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/import"
            element={
              <RouteGuard screenId="import">
                <ImportPage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/employees"
            element={
              <RouteGuard screenId="employees">
                <EmployeesPage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/accounts"
            element={
              <RouteGuard screenId="accounts">
                <AccountsPage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/accounts/migration"
            element={
              canManageMigration ? (
                <AccountMigrationPage />
              ) : (
                <div className="rounded-card border border-red-200 bg-white p-8 text-center max-w-lg mx-auto my-8 shadow-sm">
                  <div className="w-12 h-12 rounded-full bg-red-50 text-brand-red flex items-center justify-center mx-auto mb-3">
                    <ShieldAlert className="w-6 h-6" />
                  </div>
                  <h2 className="text-base font-bold text-slate-900">403 – Chỉ dành cho Quản trị viên hệ thống</h2>
                  <p className="mt-2 text-xs text-slate-600">
                    Màn hình Di chuyển Supabase Auth yêu cầu quyền <code>account.manage</code> (Admin).
                  </p>
                  <div className="mt-5">
                    <Link
                      to={defaultHome}
                      className="inline-flex items-center px-4 py-2 rounded-lg bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700"
                    >
                      Quay về trang chính
                    </Link>
                  </div>
                </div>
              )
            }
          />
          <Route
            path="/admin/system"
            element={
              <RouteGuard screenId="system_dashboard">
                <SystemDashboardPage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/rbac"
            element={
              <RouteGuard screenId="rbac">
                <RbacManagementPage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/audit"
            element={
              <RouteGuard screenId="audit">
                <AuditLogsPage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/rag"
            element={
              <RouteGuard screenId="rag">
                <RagKnowledgePage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/config"
            element={
              <RouteGuard screenId="system_config">
                <SystemConfigPage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/face"
            element={
              <RouteGuard screenId="face_management">
                <FaceManagementPage />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/kiosk"
            element={
              <RouteGuard screenId="kiosk_devices">
                <KioskDevicesPage initialTab="devices" />
              </RouteGuard>
            }
          />
          <Route
            path="/admin/kiosk/config"
            element={
              <RouteGuard screenId="kiosk_config">
                <KioskDevicesPage initialTab="config" />
              </RouteGuard>
            }
          />
            <Route path="*" element={<Navigate to={defaultHome} replace />} />
          </Routes>
        </Suspense>
      </RouteErrorBoundary>
    </AppShell>
  );
};

export const App: React.FC = () => (
  <AuthProvider>
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  </AuthProvider>
);

export default App;

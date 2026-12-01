import React, { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  LayoutDashboard,
  Clock,
  CalendarDays,
  AlertTriangle,
  Sparkles,
  FileSpreadsheet,
  UserCircle,
  UploadCloud,
  Users,
  ShieldCheck,
  BarChart3,
  ServerCog,
  KeyRound,
  ScrollText,
  BookOpen,
  Settings,
  Camera,
  SlidersHorizontal,
  Menu,
  X,
  ChevronLeft,
  ChevronRight,
  ChevronDown,
  LogOut,
  CheckCircle2,
  AlertCircle,
  Info,
  Calendar,
} from 'lucide-react';
import {
  getDataScopeLabel,
  getScreenTitle,
  getVisibleNavGroups,
  SITEMAP_SCREENS,
} from '../../config/navigation';
import { useAuth } from '../../context/AuthContext';
import { NavIconName } from '../../types/navigation';
import { NotificationBell } from './NotificationBell';

const iconMap: Record<NavIconName, React.ReactNode> = {
  LayoutDashboard: <LayoutDashboard className="w-[17px] h-[17px] shrink-0" />,
  Clock: <Clock className="w-[17px] h-[17px] shrink-0" />,
  CalendarDays: <CalendarDays className="w-[17px] h-[17px] shrink-0" />,
  AlertTriangle: <AlertTriangle className="w-[17px] h-[17px] shrink-0" />,
  Sparkles: <Sparkles className="w-[17px] h-[17px] shrink-0" />,
  FileSpreadsheet: <FileSpreadsheet className="w-[17px] h-[17px] shrink-0" />,
  UserCircle: <UserCircle className="w-[17px] h-[17px] shrink-0" />,
  UploadCloud: <UploadCloud className="w-[17px] h-[17px] shrink-0" />,
  Users: <Users className="w-[17px] h-[17px] shrink-0" />,
  ShieldCheck: <ShieldCheck className="w-[17px] h-[17px] shrink-0" />,
  BarChart3: <BarChart3 className="w-[17px] h-[17px] shrink-0" />,
  ServerCog: <ServerCog className="w-[17px] h-[17px] shrink-0" />,
  KeyRound: <KeyRound className="w-[17px] h-[17px] shrink-0" />,
  ScrollText: <ScrollText className="w-[17px] h-[17px] shrink-0" />,
  BookOpen: <BookOpen className="w-[17px] h-[17px] shrink-0" />,
  Settings: <Settings className="w-[17px] h-[17px] shrink-0" />,
  Camera: <Camera className="w-[17px] h-[17px] shrink-0" />,
  SlidersHorizontal: <SlidersHorizontal className="w-[17px] h-[17px] shrink-0" />,
};

const ROLE_LABELS_VN: Record<string, string> = {
  employee: 'Nhân viên',
  manager: 'Trưởng phòng',
  hr: 'Nhân sự (HR)',
  executive: 'Ban lãnh đạo',
  admin: 'Quản trị hệ thống',
};

function getInitials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'U';
  if (parts.length === 1) return parts[0].charAt(0).toUpperCase();
  return `${parts[0].charAt(0)}${parts[parts.length - 1].charAt(0)}`.toUpperCase();
}

export const AppShell: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const {
    user,
    logout,
    selectedPeriod,
    availablePeriods,
    setSelectedPeriod,
    toasts,
    dismissToast,
  } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const accountMenuRef = useRef<HTMLDivElement | null>(null);

  const handleLogout = async () => {
    setAccountMenuOpen(false);
    setMobileDrawerOpen(false);
    await logout();
    navigate('/login', { replace: true });
  };

  useEffect(() => {
    if (!accountMenuOpen) return;
    const onMouseDown = (e: MouseEvent) => {
      if (accountMenuRef.current && !accountMenuRef.current.contains(e.target as Node)) {
        setAccountMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setAccountMenuOpen(false);
    };
    document.addEventListener('mousedown', onMouseDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onMouseDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [accountMenuOpen]);

  useEffect(() => {
    setMobileDrawerOpen(false);
    setAccountMenuOpen(false);
  }, [location.pathname]);

  if (!user) return null;

  const visibleGroups = getVisibleNavGroups(user);
  // Match longest path first so /admin/kiosk/config matches before /admin/kiosk
  const currentScreen = [...SITEMAP_SCREENS]
    .sort((a, b) => b.path.length - a.path.length)
    .find((s) => location.pathname === s.path || location.pathname.startsWith(`${s.path}/`));

  const pageTitle =
    location.pathname === '/attendance/audit'
      ? 'Lịch sử duyệt chấm công'
      : location.pathname === '/admin/accounts/migration'
        ? 'Di chuyển Supabase Auth'
        : currentScreen
          ? getScreenTitle(currentScreen, user.role)
          : 'Tổng quan';

  const breadcrumbGroup =
    location.pathname === '/attendance/audit'
      ? 'Không gian làm việc'
      : location.pathname === '/admin/accounts/migration'
        ? 'Quản trị'
        : currentScreen?.group ?? 'HR Portal';

  const showPeriodFilter = currentScreen?.syncPeriodFilter ?? false;
  const dataScopeText = getDataScopeLabel(user.role);
  const roleLabel = ROLE_LABELS_VN[user.role] ?? user.role.toUpperCase();
  const initials = getInitials(user.full_name);

  const renderSidebarContent = (isMobile = false) => {
    const isExpanded = !sidebarCollapsed || isMobile;
    return (
      <div className="flex flex-col h-full bg-brand-navy text-white border-r border-slate-900/20 select-none">
        {/* Brand Header */}
        <div className="h-16 flex items-center justify-between px-4 border-b border-white/10 shrink-0">
          <div className="flex items-center gap-3 overflow-hidden">
            <div className="relative w-9 h-9 rounded-xl bg-brand-blue flex items-center justify-center font-bold text-sm text-white shadow-sm shrink-0">
              <span>HR</span>
              <span
                className="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-brand-cyan ring-2 ring-brand-navy"
                aria-hidden="true"
              />
            </div>
            {isExpanded && (
              <div className="min-w-0">
                <p className="text-[13px] font-bold leading-tight text-white truncate tracking-tight">
                  HR Attendance
                </p>
                <p className="text-[10px] tracking-[0.14em] uppercase text-cyan-300 font-semibold mt-0.5">
                  COPILOT
                </p>
              </div>
            )}
          </div>
          {isMobile ? (
            <button
              type="button"
              aria-label="Đóng menu"
              onClick={() => setMobileDrawerOpen(false)}
              className="p-1.5 rounded-lg text-slate-300 hover:bg-white/10 hover:text-white transition-colors"
            >
              <X className="w-4 h-4" />
            </button>
          ) : (
            <button
              type="button"
              aria-label={sidebarCollapsed ? 'Mở rộng sidebar' : 'Thu gọn sidebar'}
              title={sidebarCollapsed ? 'Mở rộng thanh điều hướng' : 'Thu gọn thanh điều hướng'}
              onClick={() => setSidebarCollapsed((prev) => !prev)}
              className="hidden lg:inline-flex p-1.5 rounded-lg text-slate-300 hover:bg-white/10 hover:text-white transition-colors"
            >
              {sidebarCollapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
            </button>
          )}
        </div>

        {/* Navigation Groups */}
        <nav aria-label="Điều hướng chính" className="flex-1 overflow-y-auto px-3 py-4 space-y-5">
          {visibleGroups.map(({ group, items }) => (
            <div key={group}>
              {isExpanded ? (
                <p className="px-3 mb-2 text-[10px] font-semibold uppercase tracking-[0.09em] text-blue-200/55">
                  {group}
                </p>
              ) : (
                <div className="mx-3 mb-2 border-t border-white/10" aria-hidden="true" />
              )}
              <ul className="space-y-0.5">
                {items.map((item) => {
                  const label = getScreenTitle(item, user.role);
                  const isActive =
                    location.pathname === item.path ||
                    (item.path === '/anomalies' && location.pathname.startsWith('/anomalies/')) ||
                    (item.path === '/attendance' && location.pathname === '/attendance/audit');
                  const isAiItem = item.id === 'assistant' || item.id === 'rag';
                  return (
                    <li key={item.id}>
                      <Link
                        to={item.path}
                        onClick={() => setMobileDrawerOpen(false)}
                        title={!isExpanded ? label : undefined}
                        className={`group flex items-center ${
                          isExpanded ? 'gap-3 px-3' : 'justify-center px-2'
                        } py-2.5 rounded-control text-[13px] font-medium transition-all duration-150 ${
                          isActive
                            ? 'bg-brand-blue text-white shadow-sm'
                            : 'text-slate-300 hover:bg-white/[0.08] hover:text-white'
                        }`}
                      >
                        <span
                          className={
                            isActive
                              ? 'text-white'
                              : isAiItem
                                ? 'text-brand-cyan group-hover:text-cyan-300'
                                : 'text-slate-400 group-hover:text-white'
                          }
                        >
                          {iconMap[item.iconName]}
                        </span>
                        {isExpanded && <span className="truncate">{label}</span>}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>

        {/* Sidebar Account Summary */}
        <div className="p-3 border-t border-white/10 space-y-1.5 shrink-0">
          <Link
            to="/profile"
            onClick={() => setMobileDrawerOpen(false)}
            className={`flex items-center ${
              isExpanded ? 'gap-2.5 px-2.5' : 'justify-center px-1'
            } py-2 rounded-control bg-white/[0.06] hover:bg-white/[0.11] transition-colors`}
            title={!isExpanded ? `${user.full_name} (${roleLabel})` : undefined}
          >
            <div className="w-8 h-8 rounded-lg bg-brand-blue/35 border border-blue-400/30 text-blue-100 flex items-center justify-center text-xs font-bold shrink-0">
              {initials}
            </div>
            {isExpanded && (
              <div className="min-w-0 flex-1">
                <p className="text-xs font-semibold text-white truncate leading-tight">
                  {user.full_name}
                </p>
                <p className="text-[11px] text-blue-200/70 truncate mt-0.5">
                  {user.employee_id} · {roleLabel}
                </p>
              </div>
            )}
          </Link>
          <button
            type="button"
            onClick={() => void handleLogout()}
            title={!isExpanded ? 'Đăng xuất' : undefined}
            className={`w-full flex items-center justify-center gap-2 px-3 py-2 rounded-control text-xs font-medium text-slate-300 hover:bg-white/10 hover:text-white transition-colors`}
          >
            <LogOut className="w-3.5 h-3.5 shrink-0" />
            {isExpanded && <span>Đăng xuất</span>}
          </button>
        </div>
      </div>
    );
  };

  return (
    <div className="min-h-screen flex bg-brand-bg text-slate-900">
      {/* Desktop Persistent Sidebar */}
      <aside
        className={`hidden lg:block shrink-0 transition-[width] duration-200 ease-out ${
          sidebarCollapsed ? 'w-[72px]' : 'w-[252px]'
        }`}
      >
        <div className="sticky top-0 h-screen">{renderSidebarContent(false)}</div>
      </aside>

      {/* Mobile / Tablet Slide-over Sidebar */}
      {mobileDrawerOpen && (
        <div className="fixed inset-0 z-40 lg:hidden flex">
          <div
            className="fixed inset-0 bg-slate-900/50 backdrop-blur-[1px]"
            onClick={() => setMobileDrawerOpen(false)}
          />
          <div className="relative z-50 w-[264px] max-w-[82vw] h-full shadow-2xl">
            {renderSidebarContent(true)}
          </div>
        </div>
      )}

      {/* Right Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Clean Enterprise Topbar */}
        <header className="sticky top-0 z-20 h-16 bg-white/95 backdrop-blur-sm border-b border-brand-border px-4 sm:px-6 lg:px-7 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              aria-label="Mở menu điều hướng"
              onClick={() => setMobileDrawerOpen(true)}
              className="lg:hidden w-9 h-9 inline-flex items-center justify-center rounded-control border border-brand-border bg-white text-slate-700 hover:bg-slate-50 transition-colors shrink-0"
            >
              <Menu className="w-4 h-4" />
            </button>
            <div className="min-w-0">
              <div className="hidden sm:flex items-center gap-1.5 text-[11px] text-slate-400 leading-none mb-1">
                <span className="truncate">{breadcrumbGroup}</span>
                <span>/</span>
                <span className="font-medium text-slate-600 truncate">{pageTitle}</span>
              </div>
              <div className="flex items-center gap-2 min-w-0">
                <h1 className="text-[15px] sm:text-base font-semibold text-slate-900 truncate tracking-tight">
                  {pageTitle}
                </h1>
                <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-slate-100 text-slate-600 border border-brand-border whitespace-nowrap shrink-0">
                  {dataScopeText}
                </span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 sm:gap-2.5 shrink-0">
            {showPeriodFilter && (
              <div className="relative flex items-center">
                <Calendar className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 pointer-events-none hidden sm:block" />
                <select
                  aria-label="Chọn kỳ tháng"
                  value={selectedPeriod}
                  onChange={(e) => setSelectedPeriod(e.target.value)}
                  className="h-9 pl-2.5 sm:pl-8 pr-2.5 rounded-control border border-brand-border bg-slate-50/80 text-xs font-medium text-slate-700 hover:border-slate-300 focus:bg-white focus:outline-none focus:border-brand-blue whitespace-nowrap transition-colors"
                >
                  {availablePeriods.map((p) => (
                    <option key={p.value} value={p.value}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <NotificationBell />

            {/* Account Menu Dropdown */}
            <div ref={accountMenuRef} className="relative">
              <button
                type="button"
                aria-label="Menu tài khoản"
                aria-expanded={accountMenuOpen}
                aria-haspopup="menu"
                onClick={() => setAccountMenuOpen((prev) => !prev)}
                className="flex items-center gap-2 h-9 pl-1.5 pr-2 sm:pr-2.5 rounded-control border border-brand-border bg-white hover:bg-slate-50 transition-colors"
              >
                <span className="w-6 h-6 rounded-md bg-brand-navy text-white font-semibold text-[11px] flex items-center justify-center shrink-0">
                  {initials}
                </span>
                <div className="hidden md:block text-left leading-tight max-w-[130px]">
                  <p className="text-xs font-semibold text-slate-800 truncate">{user.full_name}</p>
                </div>
                <ChevronDown className="w-3.5 h-3.5 text-slate-400 hidden sm:block shrink-0" />
              </button>

              {accountMenuOpen && (
                <div
                  role="menu"
                  className="animate-ui-enter absolute right-0 mt-2 w-60 rounded-card border border-brand-border bg-white shadow-popover py-1.5 z-40"
                >
                  <div className="px-3.5 py-2.5 border-b border-slate-100">
                    <p className="text-xs font-semibold text-slate-900 truncate">{user.full_name}</p>
                    <p className="text-[11px] text-slate-500 truncate mt-0.5">
                      {user.email || user.username}
                    </p>
                    <div className="mt-1.5 flex items-center gap-1.5 flex-wrap">
                      <span className="px-2 py-0.5 rounded-full bg-blue-50 text-brand-blue text-[10px] font-semibold border border-blue-100">
                        {roleLabel}
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 text-[10px] font-medium">
                        {user.employee_id}
                      </span>
                    </div>
                  </div>
                  <div className="p-1">
                    <Link
                      role="menuitem"
                      to="/profile"
                      onClick={() => setAccountMenuOpen(false)}
                      className="flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-xs font-medium text-slate-700 hover:bg-slate-50 hover:text-slate-900 transition-colors"
                    >
                      <UserCircle className="w-4 h-4 text-slate-400" />
                      <span>Hồ sơ cá nhân</span>
                    </Link>
                    <button
                      role="menuitem"
                      type="button"
                      onClick={() => void handleLogout()}
                      className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-xs font-medium text-brand-red hover:bg-red-50 transition-colors"
                    >
                      <LogOut className="w-4 h-4" />
                      <span>Đăng xuất</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </header>

        {/* Main Workspace Container */}
        <main className="flex-1 p-4 sm:p-6 lg:p-7 max-w-[1480px] w-full mx-auto min-w-0">
          {children}
        </main>
      </div>

      {/* Toast Notifications */}
      <div className="fixed bottom-4 right-4 z-50 space-y-2 max-w-sm w-[calc(100vw-2rem)] pointer-events-none">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`animate-ui-enter pointer-events-auto flex items-start gap-2.5 px-4 py-3 rounded-card border shadow-popover text-xs font-medium bg-white ${
              t.type === 'error'
                ? 'border-red-200 text-brand-red'
                : t.type === 'info'
                  ? 'border-sky-200 text-brand-info'
                  : 'border-emerald-200 text-brand-green'
            }`}
          >
            {t.type === 'error' ? (
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            ) : t.type === 'info' ? (
              <Info className="w-4 h-4 shrink-0 mt-0.5" />
            ) : (
              <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
            )}
            <span className="flex-1 text-slate-800 leading-relaxed">{t.text}</span>
            <button
              type="button"
              aria-label="Đóng thông báo"
              onClick={() => dismissToast(t.id)}
              className="text-slate-400 hover:text-slate-600 p-0.5 rounded"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
};

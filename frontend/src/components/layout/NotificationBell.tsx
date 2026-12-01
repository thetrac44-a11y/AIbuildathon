import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  Bell,
  CalendarDays,
  Check,
  CheckCheck,
  Clock,
  Inbox,
  RefreshCw,
  UserCheck,
  AlertCircle,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { ApiError, apiFetch } from '../../lib/api';

export interface NotificationItem {
  id: number;
  recipient_user_id: string;
  event_type: string;
  title: string;
  message: string;
  link_path: string | null;
  entity_type: string | null;
  entity_id: string | null;
  priority: 'low' | 'normal' | 'high' | 'urgent';
  is_read: boolean;
  read_at: string | null;
  created_at: string;
}

interface NotificationsListResponse {
  total: number;
  unread_count: number;
  page: number;
  page_size: number;
  total_pages: number;
  has_more: boolean;
  items: NotificationItem[];
}

interface UnreadCountResponse {
  unread_count: number;
}

interface MarkReadResponse {
  status: string;
  notification: NotificationItem;
  unread_count: number;
}

interface ReadAllResponse {
  status: string;
  updated_count: number;
  unread_count: number;
}

const PAGE_SIZE = 15;

export function formatNotificationTime(raw: string): string {
  if (!raw) return '';
  const normalized = raw.includes('T') ? raw : raw.replace(' ', 'T');
  const parsed = new Date(normalized);
  if (Number.isNaN(parsed.getTime())) {
    return raw.slice(0, 16);
  }
  const diffSec = Math.floor((Date.now() - parsed.getTime()) / 1000);
  if (diffSec >= 0 && diffSec < 60) return 'Vừa xong';
  if (diffSec >= 60 && diffSec < 3600) return `${Math.floor(diffSec / 60)} phút trước`;
  if (diffSec >= 3600 && diffSec < 86400) return `${Math.floor(diffSec / 3600)} giờ trước`;
  const dd = String(parsed.getDate()).padStart(2, '0');
  const mm = String(parsed.getMonth() + 1).padStart(2, '0');
  const hh = String(parsed.getHours()).padStart(2, '0');
  const mi = String(parsed.getMinutes()).padStart(2, '0');
  return `${dd}/${mm} ${hh}:${mi}`;
}

function renderEventIcon(eventType: string, priority: string) {
  if (eventType === 'anomaly_detected') {
    return (
      <span
        className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${
          priority === 'high' || priority === 'urgent'
            ? 'bg-red-50 text-brand-red'
            : 'bg-amber-50 text-amber-600'
        }`}
      >
        <AlertTriangle className="w-4 h-4" />
      </span>
    );
  }
  if (eventType.startsWith('leave_')) {
    return (
      <span className="w-8 h-8 rounded-lg bg-blue-50 text-brand-blue flex items-center justify-center shrink-0">
        <CalendarDays className="w-4 h-4" />
      </span>
    );
  }
  if (eventType === 'attendance_updated') {
    return (
      <span className="w-8 h-8 rounded-lg bg-emerald-50 text-brand-green flex items-center justify-center shrink-0">
        <Clock className="w-4 h-4" />
      </span>
    );
  }
  if (eventType === 'account_created') {
    return (
      <span className="w-8 h-8 rounded-lg bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
        <UserCheck className="w-4 h-4" />
      </span>
    );
  }
  return (
    <span className="w-8 h-8 rounded-lg bg-slate-100 text-slate-600 flex items-center justify-center shrink-0">
      <Bell className="w-4 h-4" />
    </span>
  );
}

function isSafeInternalPath(path: string | null): path is string {
  return Boolean(path && path.startsWith('/') && !path.startsWith('//'));
}

export const NotificationBell: React.FC = () => {
  const { user, showToast } = useAuth();
  const navigate = useNavigate();
  const containerRef = useRef<HTMLDivElement | null>(null);

  const [open, setOpen] = useState(false);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [markingId, setMarkingId] = useState<number | null>(null);
  const [markingAll, setMarkingAll] = useState(false);

  const fetchUnreadCount = useCallback(async () => {
    if (!user) return;
    try {
      const data = await apiFetch<UnreadCountResponse>('/notifications/unread-count');
      if (data && typeof data.unread_count === 'number') {
        setUnreadCount(data.unread_count);
      }
    } catch {
      // Silent background badge refresh failure; full error shown when dropdown opens
    }
  }, [user]);

  const fetchNotifications = useCallback(
    async (targetPage = 1, append = false, filterUnread = unreadOnly) => {
      if (!user) return;
      if (append) {
        setLoadingMore(true);
      } else {
        setLoading(true);
      }
      setError(null);
      try {
        const params = new URLSearchParams({
          page: String(targetPage),
          page_size: String(PAGE_SIZE),
          unread_only: String(filterUnread),
        });
        const data = await apiFetch<NotificationsListResponse>(`/notifications?${params.toString()}`);
        const nextItems = Array.isArray(data?.items) ? data.items : [];
        setItems((prev) => (append ? [...prev, ...nextItems] : nextItems));
        setPage(data?.page ?? targetPage);
        setHasMore(Boolean(data?.has_more));
        if (typeof data?.unread_count === 'number') {
          setUnreadCount(data.unread_count);
        }
      } catch (err) {
        const message =
          err instanceof ApiError ? err.message : 'Không thể tải danh sách thông báo. Vui lòng thử lại.';
        setError(message);
      } finally {
        setLoading(false);
        setLoadingMore(false);
      }
    },
    [user, unreadOnly]
  );

  // Initial unread badge fetch & 60s polling
  useEffect(() => {
    if (!user) {
      setUnreadCount(0);
      setItems([]);
      setOpen(false);
      return;
    }
    void fetchUnreadCount();
    const timer = window.setInterval(() => {
      void fetchUnreadCount();
    }, 60000);
    return () => window.clearInterval(timer);
  }, [user, fetchUnreadCount]);

  // Refresh data every time dropdown opens or filter toggles while open
  useEffect(() => {
    if (open) {
      void fetchNotifications(1, false, unreadOnly);
    }
  }, [open, unreadOnly, fetchNotifications]);

  // Close on click outside or Escape
  useEffect(() => {
    if (!open) return;
    const handleMouseDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleMouseDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleMouseDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  const handleMarkRead = async (item: NotificationItem, e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    if (item.is_read || markingId === item.id) return;
    setMarkingId(item.id);
    try {
      const resp = await apiFetch<MarkReadResponse>(`/notifications/${item.id}/read`, {
        method: 'PATCH',
      });
      setItems((prev) =>
        unreadOnly
          ? prev.filter((n) => n.id !== item.id)
          : prev.map((n) => (n.id === item.id ? { ...n, ...resp.notification, is_read: true } : n))
      );
      if (typeof resp?.unread_count === 'number') {
        setUnreadCount(resp.unread_count);
      } else {
        setUnreadCount((c) => Math.max(0, c - 1));
      }
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể đánh dấu đã đọc.', 'error');
    } finally {
      setMarkingId(null);
    }
  };

  const handleReadAll = async () => {
    if (unreadCount === 0 || markingAll) return;
    setMarkingAll(true);
    try {
      const resp = await apiFetch<ReadAllResponse>('/notifications/read-all', {
        method: 'POST',
      });
      setItems((prev) =>
        unreadOnly ? [] : prev.map((n) => ({ ...n, is_read: true, read_at: n.read_at || new Date().toISOString() }))
      );
      setUnreadCount(typeof resp?.unread_count === 'number' ? resp.unread_count : 0);
      showToast('Đã đánh dấu tất cả thông báo là đã đọc.', 'success');
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể đánh dấu tất cả đã đọc.', 'error');
    } finally {
      setMarkingAll(false);
    }
  };

  const handleNotificationClick = async (item: NotificationItem) => {
    if (!item.is_read) {
      void handleMarkRead(item);
    }
    setOpen(false);
    if (isSafeInternalPath(item.link_path)) {
      navigate(item.link_path);
    }
  };

  if (!user) return null;

  const badgeLabel = unreadCount > 99 ? '99+' : String(unreadCount);

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        aria-label={unreadCount > 0 ? `Thông báo (${unreadCount} chưa đọc)` : 'Thông báo'}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((prev) => !prev)}
        className={`w-9 h-9 inline-flex items-center justify-center rounded-control border transition-colors relative ${
          open
            ? 'border-brand-blue bg-blue-50 text-brand-blue'
            : 'border-brand-border bg-white text-slate-600 hover:bg-slate-50 hover:text-slate-900'
        }`}
      >
        <Bell className="w-4 h-4" />
        {unreadCount > 0 && (
          <span
            data-testid="notification-unread-badge"
            className="absolute -top-1.5 -right-1.5 min-w-[18px] h-[18px] px-1 rounded-full bg-brand-red text-white text-[10px] font-bold leading-none flex items-center justify-center ring-2 ring-white"
          >
            {badgeLabel}
          </span>
        )}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Trung tâm thông báo"
          data-testid="notification-dropdown"
          className="fixed inset-x-3 top-16 sm:inset-x-auto sm:right-4 sm:w-[396px] lg:absolute lg:right-0 lg:top-auto lg:mt-2 max-w-[calc(100vw-1.5rem)] bg-white rounded-2xl border border-brand-border shadow-xl z-40 overflow-hidden flex flex-col max-h-[min(78vh,540px)]"
        >
          {/* Header */}
          <div className="px-4 py-3 border-b border-brand-border flex flex-wrap items-center justify-between gap-x-2 gap-y-1.5 bg-slate-50/70">
            <div className="flex items-center gap-2 shrink-0">
              <h2 className="text-sm font-bold text-slate-900 whitespace-nowrap">Thông báo</h2>
              {unreadCount > 0 && (
                <span className="px-2 py-0.5 rounded-full bg-red-50 text-brand-red text-[11px] font-semibold whitespace-nowrap">
                  {unreadCount} chưa đọc
                </span>
              )}
            </div>
            <div className="flex items-center gap-1 shrink-0 ml-auto">
              <button
                type="button"
                aria-label="Làm mới thông báo"
                onClick={() => void fetchNotifications(1, false, unreadOnly)}
                disabled={loading}
                className="p-1.5 rounded-lg text-slate-500 hover:text-slate-800 hover:bg-white transition-colors disabled:opacity-50"
                title="Làm mới"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
              </button>
              <button
                type="button"
                onClick={() => void handleReadAll()}
                disabled={unreadCount === 0 || markingAll}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-semibold text-brand-blue hover:bg-blue-50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors whitespace-nowrap"
              >
                <CheckCheck className="w-3.5 h-3.5 shrink-0" />
                <span>Đánh dấu tất cả đã đọc</span>
              </button>
            </div>
          </div>

          {/* Filter Tabs */}
          <div className="px-4 py-2 border-b border-brand-border flex items-center gap-2 bg-white">
            <button
              type="button"
              onClick={() => setUnreadOnly(false)}
              className={`px-2.5 py-1 rounded-lg text-xs font-medium transition-colors ${
                !unreadOnly ? 'bg-brand-blue text-white' : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              Tất cả
            </button>
            <button
              type="button"
              onClick={() => setUnreadOnly(true)}
              className={`px-2.5 py-1 rounded-lg text-xs font-medium transition-colors ${
                unreadOnly ? 'bg-brand-blue text-white' : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              Chưa đọc{unreadCount > 0 ? ` (${unreadCount})` : ''}
            </button>
          </div>

          {/* Body */}
          <div className="flex-1 overflow-y-auto divide-y divide-slate-100">
            {loading ? (
              <div data-testid="notification-loading" className="p-4 space-y-3">
                {[1, 2, 3].map((idx) => (
                  <div key={idx} className="flex items-start gap-3 animate-pulse">
                    <div className="w-8 h-8 rounded-lg bg-slate-200 shrink-0" />
                    <div className="flex-1 space-y-2">
                      <div className="h-3 bg-slate-200 rounded w-3/4" />
                      <div className="h-2.5 bg-slate-100 rounded w-full" />
                      <div className="h-2 bg-slate-100 rounded w-1/3" />
                    </div>
                  </div>
                ))}
              </div>
            ) : error ? (
              <div data-testid="notification-error" className="p-6 text-center space-y-2.5">
                <AlertCircle className="w-7 h-7 text-brand-red mx-auto" />
                <p className="text-xs font-medium text-slate-700">{error}</p>
                <button
                  type="button"
                  onClick={() => void fetchNotifications(1, false, unreadOnly)}
                  className="px-3 py-1.5 rounded-lg bg-brand-blue text-white text-xs font-medium hover:bg-blue-700"
                >
                  Thử lại
                </button>
              </div>
            ) : items.length === 0 ? (
              <div data-testid="notification-empty" className="p-8 text-center space-y-2">
                <Inbox className="w-8 h-8 text-slate-300 mx-auto" />
                <p className="text-xs font-semibold text-slate-700">
                  {unreadOnly ? 'Không có thông báo chưa đọc' : 'Chưa có thông báo nào'}
                </p>
                <p className="text-[11px] text-slate-500">
                  {unreadOnly
                    ? 'Bạn đã xem hết các thông báo gửi đến tài khoản này.'
                    : 'Các cập nhật về nghỉ phép, chấm công và cảnh báo sẽ hiển thị tại đây.'}
                </p>
              </div>
            ) : (
              <>
                {items.map((item) => (
                  <div
                    key={item.id}
                    data-testid={`notification-item-${item.id}`}
                    onClick={() => void handleNotificationClick(item)}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        void handleNotificationClick(item);
                      }
                    }}
                    className={`w-full text-left px-4 py-3 flex items-start gap-3 transition-colors cursor-pointer ${
                      item.is_read
                        ? 'bg-white hover:bg-slate-50'
                        : 'bg-blue-50/55 hover:bg-blue-50/90'
                    }`}
                  >
                    {renderEventIcon(item.event_type, item.priority)}
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex items-start justify-between gap-2">
                        <p
                          className={`text-xs leading-snug break-words ${
                            item.is_read ? 'font-medium text-slate-700' : 'font-bold text-slate-900'
                          }`}
                        >
                          {item.title}
                        </p>
                        {!item.is_read && (
                          <span
                            className="w-2 h-2 rounded-full bg-brand-blue shrink-0 mt-1"
                            title="Chưa đọc"
                          />
                        )}
                      </div>
                      <p className="text-[11px] text-slate-600 leading-relaxed line-clamp-2 break-words">
                        {item.message}
                      </p>
                      <div className="flex items-center justify-between gap-2 pt-0.5 flex-wrap">
                        <div className="flex items-center gap-2 text-[10px] text-slate-400">
                          <span>{formatNotificationTime(item.created_at)}</span>
                          <span>·</span>
                          <span className={item.is_read ? 'text-slate-400' : 'text-brand-blue font-semibold'}>
                            {item.is_read ? 'Đã đọc' : 'Chưa đọc'}
                          </span>
                          {(item.priority === 'high' || item.priority === 'urgent') && (
                            <span className="px-1.5 py-0.5 rounded bg-red-50 text-brand-red font-semibold">
                              Ưu tiên cao
                            </span>
                          )}
                        </div>
                        {!item.is_read && (
                          <button
                            type="button"
                            onClick={(e) => void handleMarkRead(item, e)}
                            disabled={markingId === item.id}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-semibold text-brand-blue bg-white border border-blue-200 hover:bg-blue-50 disabled:opacity-50"
                          >
                            <Check className="w-3 h-3" />
                            <span>Đánh dấu đã đọc</span>
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
                {hasMore && (
                  <div className="p-2.5 text-center bg-slate-50/50">
                    <button
                      type="button"
                      onClick={() => void fetchNotifications(page + 1, true, unreadOnly)}
                      disabled={loadingMore}
                      className="text-xs font-semibold text-brand-blue hover:underline disabled:opacity-50"
                    >
                      {loadingMore ? 'Đang tải thêm...' : 'Xem thêm thông báo'}
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

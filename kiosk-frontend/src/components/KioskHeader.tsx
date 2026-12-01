import React, { useEffect, useState } from 'react';
import { Clock, Maximize2, Minimize2, Settings2 } from 'lucide-react';
import { KioskDeviceInfo } from '../types/kiosk';

const VIETNAM_TIMEZONE = 'Asia/Ho_Chi_Minh';

interface KioskHeaderProps {
  device: KioskDeviceInfo;
  engineReady: boolean;
  backendOnline: boolean;
  onOpenToday: () => void;
  onOpenSettings: () => void;
}

export function formatKioskClockVietnam(now: Date): { timeStr: string; dateStr: string } {
  const timeParts = new Intl.DateTimeFormat('en-GB', {
    timeZone: VIETNAM_TIMEZONE,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).formatToParts(now);

  const hh = timeParts.find((p) => p.type === 'hour')?.value ?? '00';
  const mm = timeParts.find((p) => p.type === 'minute')?.value ?? '00';
  const ss = timeParts.find((p) => p.type === 'second')?.value ?? '00';
  const timeStr = `${hh}:${mm}:${ss}`;

  const dateParts = new Intl.DateTimeFormat('vi-VN', {
    timeZone: VIETNAM_TIMEZONE,
    weekday: 'long',
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  }).formatToParts(now);

  const weekday = dateParts.find((p) => p.type === 'weekday')?.value ?? '';
  const day = dateParts.find((p) => p.type === 'day')?.value ?? '01';
  const month = dateParts.find((p) => p.type === 'month')?.value ?? '01';
  const year = dateParts.find((p) => p.type === 'year')?.value ?? '2026';
  const normalizedWeekday = weekday
    ? weekday.charAt(0).toUpperCase() + weekday.slice(1)
    : '';
  const dateStr = normalizedWeekday
    ? `${normalizedWeekday}, ngày ${day}/${month}/${year}`
    : `Ngày ${day}/${month}/${year}`;

  return { timeStr, dateStr };
}

export const KioskHeader: React.FC<KioskHeaderProps> = ({
  device,
  engineReady,
  backendOnline,
  onOpenToday,
  onOpenSettings,
}) => {
  const [now, setNow] = useState<Date>(() => new Date());
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);

  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    const onFsChange = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, []);

  const toggleFullscreen = () => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen?.().catch(() => {});
    } else {
      document.exitFullscreen?.().catch(() => {});
    }
  };

  const { timeStr, dateStr } = formatKioskClockVietnam(now);
  const deviceActive = Boolean(device.is_active) && device.device_status === 'active';

  return (
    <header className="kiosk-header">
      {/* Left: Enterprise Brand */}
      <div className="kiosk-brand">
        <div className="kiosk-brand-mark" aria-hidden="true">
          F
        </div>
        <div className="kiosk-brand-title">
          <strong>FaceFlow</strong>
          <span className="kiosk-brand-sep" aria-hidden="true" />
          <span className="kiosk-brand-system">HR Attendance Copilot</span>
        </div>
      </div>

      {/* Center: Real-time Clock synchronized to Asia/Ho_Chi_Minh */}
      <div className="kiosk-header-clock" aria-label="Đồng hồ thời gian thực và ngày hiện tại">
        <span className="kiosk-clock-time" data-testid="kiosk-clock-time">
          {timeStr}
        </span>
        <span className="kiosk-clock-date" data-testid="kiosk-clock-date">
          {dateStr}
        </span>
      </div>

      {/* Right: Backend Status, Kiosk Status, Today, Settings & Fullscreen */}
      <div className="kiosk-header-right">
        <div
          className={`kiosk-pill ${backendOnline && engineReady ? 'online' : 'error'}`}
          title="Trạng thái kết nối Backend"
        >
          <span className={`kiosk-dot ${backendOnline && engineReady ? 'online' : 'error'}`} />
          <span>
            {!backendOnline
              ? 'Backend: Mất kết nối'
              : engineReady
                ? 'Backend: Trực tuyến'
                : 'Mô hình chưa sẵn sàng'}
          </span>
        </div>

        <div
          className={`kiosk-pill hide-sm hide-md ${deviceActive ? 'online' : 'error'}`}
          title={`Thiết bị Kiosk: ${device.device_name} (${device.kiosk_device_id})`}
        >
          <span className={`kiosk-dot ${deviceActive ? 'online' : 'error'}`} />
          <span>Kiosk: {deviceActive ? 'Hoạt động' : 'Tạm khóa'}</span>
        </div>

        <button
          type="button"
          className="kiosk-icon-btn"
          onClick={onOpenToday}
          aria-label="Chấm công hôm nay"
          title="Xem danh sách chấm công hôm nay"
        >
          <Clock size={14} />
          <span>Hôm nay</span>
        </button>

        <button
          type="button"
          className="kiosk-icon-btn"
          onClick={onOpenSettings}
          aria-label="Cài đặt thiết bị"
          title="Cài đặt thiết bị & camera"
        >
          <Settings2 size={14} />
          <span>Cài đặt</span>
        </button>

        <button
          type="button"
          className="kiosk-icon-btn"
          onClick={toggleFullscreen}
          aria-label={isFullscreen ? 'Thoát toàn màn hình' : 'Toàn màn hình'}
          title={isFullscreen ? 'Thoát toàn màn hình' : 'Chế độ toàn màn hình'}
        >
          {isFullscreen ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
        </button>
      </div>
    </header>
  );
};

import React, { useEffect } from 'react';
import { RefreshCw, ShieldAlert, ShieldOff } from 'lucide-react';

interface DeviceUnregisteredPageProps {
  reason: 'unregistered' | 'revoked';
  notice?: string | null;
  checking: boolean;
  onRecheck: () => void;
}

/**
 * Employee-facing locked notice when the Kiosk device is not registered or has been revoked.
 * STRICTLY contains ZERO Device ID / Pairing Code input forms for employees.
 */
export const DeviceUnregisteredPage: React.FC<DeviceUnregisteredPageProps> = ({
  reason,
  notice,
  checking,
  onRecheck,
}) => {
  // Automatically re-check every 20s in case HR/Admin restores or activates this device
  useEffect(() => {
    const id = window.setInterval(() => {
      onRecheck();
    }, 20000);
    return () => window.clearInterval(id);
  }, [onRecheck]);

  const isRevoked = reason === 'revoked';

  return (
    <div className="ff-activation-page">
      <div className="ff-activation-card" style={{ maxWidth: 520, textAlign: 'center' }}>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 12,
            marginBottom: 22,
          }}
        >
          <div className="kiosk-brand-mark" aria-hidden="true">
            F
          </div>
          <div style={{ textAlign: 'left' }}>
            <strong style={{ display: 'block', fontSize: 20, color: '#ffffff', letterSpacing: '-0.03em' }}>
              FaceFlow
            </strong>
            <p className="ff-eyebrow" style={{ margin: 0 }}>
              HR ATTENDANCE COPILOT · FACE KIOSK
            </p>
          </div>
        </div>

        <div
          style={{
            width: 64,
            height: 64,
            borderRadius: 18,
            background: isRevoked ? 'rgba(248, 113, 113, 0.14)' : 'rgba(251, 191, 36, 0.14)',
            border: isRevoked ? '1px solid rgba(248, 113, 113, 0.4)' : '1px solid rgba(251, 191, 36, 0.4)',
            display: 'grid',
            placeItems: 'center',
            margin: '0 auto 16px',
            color: isRevoked ? '#f87171' : '#fbbf24',
          }}
        >
          {isRevoked ? <ShieldOff size={32} /> : <ShieldAlert size={32} />}
        </div>

        <h1 style={{ margin: '0 0 10px', fontSize: 22, fontWeight: 800, color: '#ffffff' }}>
          {isRevoked
            ? 'Thiết bị đã bị vô hiệu hóa hoặc thu hồi'
            : 'Thiết bị chưa được đăng ký kích hoạt'}
        </h1>

        <p className="ff-subtext" style={{ marginBottom: 16 }}>
          {isRevoked
            ? notice ||
              'Quyền chấm công của máy Kiosk này đã bị thu hồi hoặc tạm ngưng từ HR Portal. Vui lòng liên hệ bộ phận HR hoặc Quản trị viên hệ thống.'
            : 'Máy chấm công này chưa được đăng ký kích hoạt với hệ thống HR Attendance Copilot. Vui lòng liên hệ bộ phận HR hoặc Quản trị viên để thiết lập thiết bị.'}
        </p>

        <div
          className="ff-message"
          role="status"
          aria-live="polite"
          style={{ textAlign: 'left', marginTop: 0, marginBottom: 18, fontSize: 13 }}
        >
          <strong>Hướng dẫn:</strong>
          <ul style={{ margin: '6px 0 0', paddingLeft: 18, lineHeight: 1.6 }}>
            <li>Nhân viên không cần nhập mã hay đăng nhập trên máy chấm công.</li>
            <li>Bộ phận HR / Quản trị viên thực hiện kích hoạt thiết bị lần đầu từ HR Portal.</li>
            <li>Hệ thống sẽ không ghi nhận bất kỳ lượt chấm công nào khi thiết bị chưa xác thực.</li>
          </ul>
        </div>

        <button
          type="button"
          disabled={checking}
          onClick={onRecheck}
          className="ff-btn primary full"
          style={{ marginTop: 0 }}
        >
          <RefreshCw size={16} className={checking ? 'animate-spin' : ''} />
          {checking ? 'Đang kiểm tra trạng thái thiết bị...' : 'Kiểm tra lại trạng thái thiết bị'}
        </button>

        <div
          style={{
            marginTop: 18,
            paddingTop: 12,
            borderTop: '1px solid #e6eff0',
            fontSize: 12,
            color: '#6b858e',
            display: 'flex',
            justifyContent: 'space-between',
            gap: 10,
            flexWrap: 'wrap',
          }}
        >
          <span>Xác thực thiết bị HttpOnly Cookie</span>
          <span>Không lưu secret trên trình duyệt</span>
        </div>
      </div>
    </div>
  );
};

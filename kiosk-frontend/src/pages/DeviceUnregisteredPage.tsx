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
              <strong style={{ display: 'block', fontSize: 19, color: '#0f172a', letterSpacing: '-0.02em' }}>
                FaceFlow
              </strong>
              <p className="ff-eyebrow" style={{ margin: 0 }}>
                HR ATTENDANCE COPILOT · FACE KIOSK
              </p>
            </div>
          </div>

          <div
            style={{
              width: 58,
              height: 58,
              borderRadius: 12,
              background: isRevoked ? '#fef2f2' : '#fffbeb',
              border: isRevoked ? '1px solid #fecaca' : '1px solid #fde68a',
              display: 'grid',
              placeItems: 'center',
              margin: '0 auto 14px',
              color: isRevoked ? '#b91c1c' : '#b45309',
            }}
          >
            {isRevoked ? <ShieldOff size={28} /> : <ShieldAlert size={28} />}
          </div>

          <h1 style={{ margin: '0 0 10px', fontSize: 20, fontWeight: 700, color: '#0f172a' }}>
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
            borderTop: '1px solid #E2E8F0',
            fontSize: 12,
            color: '#64748B',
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

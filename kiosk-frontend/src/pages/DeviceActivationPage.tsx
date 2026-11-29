import React, { useEffect, useRef, useState } from 'react';
import { KeyRound, Loader2, MonitorSmartphone, ShieldCheck } from 'lucide-react';
import { activateKiosk, KioskApiError } from '../services/kioskApi';
import { KioskActivateResponse } from '../types/kiosk';

interface DeviceActivationPageProps {
  initialNotice?: string | null;
  onActivated: (res: KioskActivateResponse) => void;
}

/**
 * One-time HR/Admin provisioning page rendered ONLY on the dedicated `/admin-setup` route
 * (NEVER displayed on the default employee Kiosk flow `/`).
 *
 * Supports one-click auto-provisioning via URL hash:
 *   /admin-setup#device_id=KIOSK-HQ-01&code=XXXX-XXXX-XXXX
 * The hash is scrubbed immediately from browser history before activating so the one-time
 * pairing code never stays in the address bar or leaks via Referer/server logs.
 */
export const DeviceActivationPage: React.FC<DeviceActivationPageProps> = ({
  initialNotice,
  onActivated,
}) => {
  const [deviceId, setDeviceId] = useState('');
  const [pairingCode, setPairingCode] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [autoProvisioning, setAutoProvisioning] = useState(false);
  const [error, setError] = useState<string | null>(initialNotice || null);
  const autoTriedRef = useRef(false);

  useEffect(() => {
    if (autoTriedRef.current) return;
    const rawHash = window.location.hash ? window.location.hash.replace(/^#/, '') : '';
    if (!rawHash) return;

    const params = new URLSearchParams(rawHash);
    const hashDeviceId = (params.get('device_id') || '').trim().toUpperCase();
    const hashCode = (params.get('code') || '').trim().toUpperCase();
    if (!hashDeviceId || !hashCode) return;

    autoTriedRef.current = true;
    // Immediately scrub pairing credentials from address bar / browser history
    window.history.replaceState(null, '', '/admin-setup');
    setDeviceId(hashDeviceId);
    setAutoProvisioning(true);
    setError(null);

    void (async () => {
      try {
        const res = await activateKiosk(hashDeviceId, hashCode);
        onActivated(res);
      } catch (err) {
        setError(
          err instanceof KioskApiError
            ? err.message
            : 'Kích hoạt tự động thất bại. Mã kích hoạt có thể đã hết hạn hoặc đã được sử dụng.'
        );
      } finally {
        setAutoProvisioning(false);
      }
    })();
  }, [onActivated]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!deviceId.trim() || !pairingCode.trim()) {
      setError('Vui lòng nhập đầy đủ Mã thiết bị và Mã kích hoạt một lần (Pairing Code).');
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await activateKiosk(deviceId, pairingCode);
      onActivated(res);
    } catch (err) {
      setError(
        err instanceof KioskApiError
          ? err.message
          : 'Kích hoạt thiết bị thất bại. Vui lòng kiểm tra mã kích hoạt trên HR Portal.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  if (autoProvisioning) {
    return (
      <div className="ff-activation-page">
        <div className="ff-activation-card" style={{ textAlign: 'center' }}>
          <Loader2 size={36} color="#126b60" className="animate-spin" style={{ margin: '0 auto 14px' }} />
          <h1 style={{ margin: '0 0 8px', fontSize: 20, fontWeight: 800, color: '#123943' }}>
            Đang kích hoạt thiết bị {deviceId}...
          </h1>
          <p className="ff-subtext">
            Hệ thống đang xác thực mã kích hoạt một lần và thiết lập phiên HttpOnly Cookie bảo mật cho máy chấm công.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="ff-activation-page">
      <div className="ff-activation-card">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 18 }}>
          <div className="kiosk-brand-mark" aria-hidden="true">
            F
          </div>
          <div>
            <p className="ff-eyebrow" style={{ marginBottom: 2 }}>
              FACEFLOW · HR ATTENDANCE COPILOT (CHẾ ĐỘ QUẢN TRỊ VIÊN)
            </p>
            <h1 style={{ margin: 0, fontSize: 21, fontWeight: 800, color: '#ffffff' }}>
              Thiết lập Thiết bị Kiosk Lần đầu
            </h1>
          </div>
        </div>

        <p className="ff-subtext" style={{ marginBottom: 18 }}>
          Trang này chỉ dành cho <strong style={{ color: '#ffffff' }}>HR / Quản trị viên</strong> kích hoạt thiết bị lần đầu tiên.
          Sau khi kích hoạt, máy chấm công tự động ghi nhớ phiên bằng <strong style={{ color: '#ffffff' }}>HttpOnly Cookie</strong> và
          chuyển thẳng vào màn hình camera khi mở website hoặc khởi động lại trình duyệt.
        </p>

        {error && (
          <div role="alert" className="ff-message error" style={{ marginTop: 0, marginBottom: 16 }}>
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'grid', gap: 14 }}>
          <div>
            <label
              htmlFor="kiosk-device-id"
              style={{
                display: 'block',
                fontSize: 13,
                fontWeight: 700,
                color: '#486772',
                marginBottom: 6,
              }}
            >
              Mã thiết bị (Device ID) *
            </label>
            <div style={{ position: 'relative' }}>
              <MonitorSmartphone
                size={16}
                color="#718d97"
                style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)' }}
              />
              <input
                id="kiosk-device-id"
                type="text"
                required
                autoComplete="off"
                value={deviceId}
                onChange={(e) => setDeviceId(e.target.value)}
                placeholder="VD: KIOSK-HQ-01"
                className="ff-input"
                style={{ fontFamily: 'monospace' }}
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="kiosk-pairing-code"
              style={{
                display: 'block',
                fontSize: 13,
                fontWeight: 700,
                color: '#486772',
                marginBottom: 6,
              }}
            >
              Mã kích hoạt một lần (Pairing Code) *
            </label>
            <div style={{ position: 'relative' }}>
              <KeyRound
                size={16}
                color="#718d97"
                style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)' }}
              />
              <input
                id="kiosk-pairing-code"
                type="text"
                required
                autoComplete="off"
                value={pairingCode}
                onChange={(e) => setPairingCode(e.target.value)}
                placeholder="VD: ABCD-1234-EFGH"
                className="ff-input"
                style={{ fontFamily: 'monospace', textTransform: 'uppercase', letterSpacing: '0.06em' }}
              />
            </div>
          </div>

          <button type="submit" disabled={submitting} className="ff-btn primary full">
            {submitting ? (
              <>
                <Loader2 size={16} className="animate-spin" />
                Đang xác minh thiết bị...
              </>
            ) : (
              <>
                <ShieldCheck size={17} />
                Kích hoạt máy chấm công
              </>
            )}
          </button>
        </form>

        <div
          style={{
            marginTop: 20,
            paddingTop: 14,
            borderTop: '1px solid #e6eff0',
            fontSize: 12,
            color: '#6b858e',
            display: 'flex',
            justifyContent: 'space-between',
            gap: 10,
            flexWrap: 'wrap',
          }}
        >
          <span>Persistent HttpOnly Cookie Auth</span>
          <span>Không lưu secret trong localStorage</span>
        </div>
      </div>
    </div>
  );
};

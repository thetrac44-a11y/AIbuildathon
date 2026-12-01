import React from 'react';
import { KioskDeviceInfo } from '../types/kiosk';

interface KioskFooterProps {
  device: KioskDeviceInfo;
  backendOnline: boolean;
  appVersion?: string;
}

/**
 * Ultra-slim Bottom Status Bar (32px) — displays strictly non-sensitive operational info:
 * Device ID, Branch, Backend Status, and Kiosk Version (ZERO tokens/secrets).
 */
export const KioskFooter: React.FC<KioskFooterProps> = ({
  device,
  backendOnline,
  appVersion = 'v2.1.0',
}) => {
  return (
    <footer className="kiosk-footer">
      <div className="kiosk-footer-group">
        <span className="kiosk-footer-item">
          Mã thiết bị: <strong style={{ fontFamily: 'monospace' }}>{device.kiosk_device_id}</strong>
        </span>
        <span className="kiosk-footer-sep" aria-hidden="true">
          ·
        </span>
        <span className="kiosk-footer-item">
          Chi nhánh: <strong>{device.branch_name || device.location_name || device.device_name}</strong>
        </span>
      </div>

      <div className="kiosk-footer-group">
        <span className="kiosk-footer-item">
          <span className={`kiosk-dot ${backendOnline ? 'online' : 'error'}`} />
          Đồng bộ HR Portal: <strong>{backendOnline ? 'Đã kết nối' : 'Mất kết nối'}</strong>
        </span>
        <span className="kiosk-footer-sep" aria-hidden="true">
          ·
        </span>
        <span className="kiosk-footer-item">
          FaceFlow Kiosk <strong>{appVersion}</strong>
        </span>
      </div>
    </footer>
  );
};

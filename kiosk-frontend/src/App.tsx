import React, { useCallback, useEffect, useState } from 'react';
import { Loader2, RefreshCw, WifiOff } from 'lucide-react';
import { DeviceActivationPage } from './pages/DeviceActivationPage';
import { DeviceUnregisteredPage } from './pages/DeviceUnregisteredPage';
import { KioskPage } from './pages/KioskPage';
import { getKioskStatus, KioskApiError } from './services/kioskApi';
import {
  FaceEngineInfo,
  KioskActivateResponse,
  KioskDeviceInfo,
  KioskRuntimeConfig,
} from './types/kiosk';

type BootState =
  | 'checking'
  | 'activated'
  | 'unregistered'
  | 'revoked'
  | 'backend_error';

function isAdminSetupPath(): boolean {
  const path = window.location.pathname.replace(/\/+$/, '');
  return path === '/admin-setup';
}

export const App: React.FC = () => {
  const [adminSetupMode, setAdminSetupMode] = useState<boolean>(() => isAdminSetupPath());
  const [bootState, setBootState] = useState<BootState>('checking');
  const [rechecking, setRechecking] = useState<boolean>(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [device, setDevice] = useState<KioskDeviceInfo | null>(null);
  const [engine, setEngine] = useState<FaceEngineInfo | null>(null);
  const [config, setConfig] = useState<KioskRuntimeConfig | null>(null);

  const checkStatus = useCallback(async (isInitial = false) => {
    if (isInitial) {
      setBootState('checking');
    } else {
      setRechecking(true);
    }
    try {
      const res = await getKioskStatus();
      setDevice(res.device);
      setEngine(res.engine);
      setConfig(res.kiosk_config);
      setNotice(null);
      setBootState('activated');
    } catch (err) {
      if (err instanceof KioskApiError) {
        if (err.status === 403) {
          setNotice(err.message);
          setBootState('revoked');
          return;
        }
        if (err.status === 401) {
          setNotice(err.message);
          setBootState('unregistered');
          return;
        }
        if (err.isNetworkError || err.status === 0 || err.status >= 500) {
          setNotice(err.message);
          setBootState('backend_error');
          return;
        }
      }
      setBootState('unregistered');
    } finally {
      setRechecking(false);
    }
  }, []);

  useEffect(() => {
    // Only auto-check on initial load of normal Kiosk route (never overwrite fresh activation state!)
    if (adminSetupMode || bootState === 'activated') {
      return;
    }
    void checkStatus(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Auto-retry backend connection every 10s when disconnected (never records fake attendance)
  useEffect(() => {
    if (bootState !== 'backend_error') return;
    const id = window.setInterval(() => {
      void checkStatus(false);
    }, 10000);
    return () => window.clearInterval(id);
  }, [bootState, checkStatus]);

  const handleActivated = useCallback((res: KioskActivateResponse) => {
    setDevice(res.device);
    setEngine(res.engine);
    setConfig(res.kiosk_config);
    setNotice(null);
    setAdminSetupMode(false);
    setBootState('activated');
    // Immediately move to clean root Kiosk URL after one-time Admin activation
    if (window.location.pathname !== '/' || window.location.hash) {
      window.history.replaceState(null, '', '/');
    }
  }, []);

  const handleSessionLost = useCallback((msg?: string, isRevoked = false) => {
    setDevice(null);
    setNotice(msg || null);
    setBootState(isRevoked ? 'revoked' : 'unregistered');
  }, []);

  const handleConfigUpdated = useCallback(
    (d: KioskDeviceInfo, e: FaceEngineInfo, c: KioskRuntimeConfig) => {
      setDevice(d);
      setEngine(e);
      setConfig(c);
    },
    []
  );

  // Dedicated one-time HR/Admin provisioning route (`/admin-setup`) — NEVER exposed on employee flow `/`
  if (adminSetupMode) {
    return <DeviceActivationPage initialNotice={notice} onActivated={handleActivated} />;
  }

  if (bootState === 'checking') {
    return (
      <div
        style={{
          minHeight: '100vh',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: 14,
          background: '#07131e',
          color: '#eef6fa',
          padding: 24,
        }}
      >
        <div className="kiosk-brand-mark" aria-hidden="true">
          F
        </div>
        <Loader2 size={28} color="#34d399" className="animate-spin" />
        <p style={{ margin: 0, fontSize: 16, fontWeight: 800, color: '#ffffff' }}>
          FaceFlow · HR Attendance Copilot
        </p>
        <p style={{ margin: 0, fontSize: 13, color: '#9cb6c7' }}>
          Đang tự động xác thực thiết bị máy chấm công...
        </p>
      </div>
    );
  }

  if (bootState === 'backend_error') {
    return (
      <div className="ff-activation-page">
        <div className="ff-activation-card" style={{ textAlign: 'center', maxWidth: 490 }}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 10,
              marginBottom: 18,
            }}
          >
            <div className="kiosk-brand-mark" aria-hidden="true">
              F
            </div>
            <div style={{ textAlign: 'left' }}>
              <strong style={{ display: 'block', fontSize: 19, color: '#ffffff' }}>FaceFlow</strong>
              <p className="ff-eyebrow" style={{ margin: 0 }}>
                HR ATTENDANCE COPILOT
              </p>
            </div>
          </div>

          <div
            style={{
              width: 60,
              height: 60,
              borderRadius: 16,
              background: 'rgba(248, 113, 113, 0.14)',
              border: '1px solid rgba(248, 113, 113, 0.42)',
              display: 'grid',
              placeItems: 'center',
              margin: '0 auto 14px',
              color: '#f87171',
            }}
          >
            <WifiOff size={28} />
          </div>
          <h1 style={{ margin: '0 0 8px', fontSize: 22, fontWeight: 800, color: '#ffffff' }}>
            Mất kết nối máy chủ HR Backend
          </h1>
          <p className="ff-subtext">
            {notice ||
              'Không thể kết nối tới máy chủ chấm công HR Attendance Copilot. Hệ thống sẽ không ghi nhận chấm công ngoại tuyến và đang tự động thử kết nối lại.'}
          </p>
          <button
            type="button"
            disabled={rechecking}
            onClick={() => void checkStatus(false)}
            className="ff-btn primary full"
            style={{ marginTop: 18 }}
          >
            <RefreshCw size={16} className={rechecking ? 'animate-spin' : ''} />
            {rechecking ? 'Đang thử kết nối lại...' : 'Thử kết nối lại'}
          </button>
        </div>
      </div>
    );
  }

  if (bootState === 'activated' && device && engine && config) {
    return (
      <KioskPage
        device={device}
        engine={engine}
        config={config}
        onSessionLost={handleSessionLost}
        onConfigUpdated={handleConfigUpdated}
      />
    );
  }

  // Unactivated or revoked device on normal Kiosk URL: NEVER display a Pairing Code form for employees!
  return (
    <DeviceUnregisteredPage
      reason={bootState === 'revoked' ? 'revoked' : 'unregistered'}
      notice={notice}
      checking={rechecking}
      onRecheck={() => void checkStatus(false)}
    />
  );
};

export default App;

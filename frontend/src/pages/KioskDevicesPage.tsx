import React, { useCallback, useEffect, useState } from 'react';
import {
  Camera,
  Copy,
  KeyRound,
  Plus,
  Power,
  RefreshCw,
  Save,
  ShieldAlert,
  ShieldOff,
  SlidersHorizontal,
  Trash2,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiFetch, ApiError } from '../lib/api';
import { ColumnDef, DataTable } from '../components/ui/DataTable';
import { StatusBadge } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { ConfirmModal } from '../components/ui/ConfirmModal';
import { Alert, Button, Card, PageHeader, Toggle } from '../components/ui';

interface KioskDeviceRow {
  kiosk_device_id: string;
  device_name: string;
  location_name: string | null;
  branch_name: string | null;
  is_active: boolean;
  device_status?: string;
  online?: boolean;
  active_sessions_count?: number;
  created_at?: string | null;
  last_seen_at: string | null;
  activated_at?: string | null;
  deactivated_at?: string | null;
}

interface KioskSettingItem {
  setting_key: string;
  setting_value: string;
  description: string | null;
}

interface PairingCodeModalData {
  kiosk_device_id: string;
  pairing_code: string;
  expires_at: string;
  ttl_minutes: number;
}

interface FaceEngineStatus {
  ready: boolean;
  model_name: string;
  model_version: string;
  onnx_provider: string;
  embedding_dimension: number;
  liveness_implemented: boolean;
  liveness_note: string;
  error: string | null;
}

export const KioskDevicesPage: React.FC<{ initialTab?: 'devices' | 'config' }> = ({ initialTab = 'devices' }) => {
  const { showToast } = useAuth();
  const [tab, setTab] = useState<'devices' | 'config'>(initialTab);
  const [devices, setDevices] = useState<KioskDeviceRow[]>([]);
  const [settings, setSettings] = useState<KioskSettingItem[]>([]);
  const [engine, setEngine] = useState<FaceEngineStatus | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [pairingInfo, setPairingInfo] = useState<PairingCodeModalData | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<KioskDeviceRow | null>(null);
  const [form, setForm] = useState({ kiosk_device_id: '', device_name: '', location_name: '', branch_name: '' });

  useEffect(() => {
    setTab(initialTab);
  }, [initialTab]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [devRes, cfgRes, faceSt] = await Promise.all([
        apiFetch<{ items: KioskDeviceRow[] }>('/kiosk/devices'),
        apiFetch<{ items: KioskSettingItem[] }>('/system/config?category=kiosk'),
        apiFetch<{ engine: FaceEngineStatus }>('/face/status').catch(() => null),
      ]);
      setDevices(devRes.items || []);
      setSettings(cfgRes.items || []);
      if (faceSt?.engine) setEngine(faceSt.engine);
      const map: Record<string, string> = {};
      for (const s of cfgRes.items || []) map[s.setting_key] = s.setting_value;
      setDraft(map);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải dữ liệu Face Kiosk.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleAddDevice = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await apiFetch<{ kiosk_device_id: string; pairing?: PairingCodeModalData | null }>(
        '/kiosk/devices',
        { method: 'POST', body: JSON.stringify(form) }
      );
      showToast(`Đã đăng ký thiết bị ${res.kiosk_device_id}.`, 'success');
      setModalOpen(false);
      setForm({ kiosk_device_id: '', device_name: '', location_name: '', branch_name: '' });
      if (res.pairing) {
        setPairingInfo(res.pairing);
      }
      void loadData();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Thêm thiết bị thất bại.', 'error');
    }
  };

  const handleIssuePairing = async (dev: KioskDeviceRow) => {
    try {
      const res = await apiFetch<PairingCodeModalData>(`/kiosk/devices/${dev.kiosk_device_id}/pairing-code`, {
        method: 'POST',
      });
      setPairingInfo(res);
      showToast(`Đã tạo mã kích hoạt mới cho ${dev.kiosk_device_id}.`, 'success');
      void loadData();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Tạo mã kích hoạt thất bại.', 'error');
    }
  };

  const handleRevokeSessions = async (dev: KioskDeviceRow) => {
    try {
      const res = await apiFetch<{ revoked_sessions: number }>(
        `/kiosk/devices/${dev.kiosk_device_id}/revoke-sessions`,
        { method: 'POST' }
      );
      showToast(`Đã thu hồi ${res.revoked_sessions} phiên đang mở trên ${dev.kiosk_device_id}.`, 'success');
      void loadData();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Thu hồi phiên thất bại.', 'error');
    }
  };

  const handleToggle = async (dev: KioskDeviceRow) => {
    try {
      await apiFetch(`/kiosk/devices/${dev.kiosk_device_id}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: !dev.is_active }),
      });
      showToast(
        `Đã ${dev.is_active ? 'vô hiệu hóa & thu hồi phiên' : 'mở lại trạng thái chờ kích hoạt'} thiết bị ${dev.kiosk_device_id}.`,
        'success'
      );
      void loadData();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Cập nhật thất bại.', 'error');
    }
  };

  const handleDeleteDevice = async () => {
    if (!deleteTarget) return;
    try {
      await apiFetch(`/kiosk/devices/${deleteTarget.kiosk_device_id}`, { method: 'DELETE' });
      showToast(`Đã xóa thiết bị ${deleteTarget.kiosk_device_id}.`, 'success');
      setDeleteTarget(null);
      void loadData();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Xóa thiết bị thất bại.', 'error');
    }
  };

  const handleSaveConfig = async () => {
    try {
      await apiFetch('/system/config', {
        method: 'PATCH',
        body: JSON.stringify({
          settings: settings.map((s) => ({ setting_key: s.setting_key, setting_value: draft[s.setting_key] ?? '' })),
        }),
      });
      showToast('Đã lưu cấu hình Face Kiosk.', 'success');
      void loadData();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Lưu cấu hình thất bại.', 'error');
    }
  };

  const kioskBaseUrl =
    ((import.meta.env?.VITE_KIOSK_URL as string | undefined) || '').replace(/\/+$/, '') ||
    `${window.location.protocol}//${window.location.hostname}:5174`;

  const getProvisionUrl = (info: PairingCodeModalData) =>
    `${kioskBaseUrl}/admin-setup#device_id=${encodeURIComponent(info.kiosk_device_id)}&code=${encodeURIComponent(info.pairing_code)}`;

  const copyPairingCode = () => {
    if (!pairingInfo) return;
    navigator.clipboard?.writeText(pairingInfo.pairing_code).catch(() => {});
    showToast('Đã sao chép mã kích hoạt vào clipboard.', 'success');
  };

  const copyProvisionLink = () => {
    if (!pairingInfo) return;
    navigator.clipboard?.writeText(getProvisionUrl(pairingInfo)).catch(() => {});
    showToast('Đã sao chép liên kết kích hoạt Kiosk (dùng 1 lần).', 'success');
  };

  const columns: ColumnDef<KioskDeviceRow>[] = [
    { key: 'kiosk_device_id', header: 'Device ID', render: (r) => <span className="font-mono font-semibold text-brand-navy">{r.kiosk_device_id}</span> },
    {
      key: 'device_name',
      header: 'Tên & Vị trí',
      render: (r) => (
        <div>
          <div className="font-semibold text-slate-900">{r.device_name}</div>
          <div className="text-[11px] text-slate-500">
            {r.location_name || '—'} · {r.branch_name || '—'}
          </div>
        </div>
      ),
    },
    {
      key: 'is_active',
      header: 'Trạng thái',
      render: (r) => {
        if (!r.is_active || r.device_status === 'disabled') {
          return <StatusBadge label="Vô hiệu hóa" variant="rejected" />;
        }
        if (r.online) {
          return <StatusBadge label="Online · Hoạt động" variant="approved" />;
        }
        if (r.device_status === 'active') {
          return <StatusBadge label="Đã kích hoạt (Offline)" variant="info" />;
        }
        return <StatusBadge label="Chờ kích hoạt" variant="pending" />;
      },
    },
    { key: 'last_seen_at', header: 'Last Seen', render: (r) => (r.last_seen_at ? String(r.last_seen_at).slice(0, 19) : '—') },
    { key: 'activated_at', header: 'Activated At', render: (r) => (r.activated_at ? String(r.activated_at).slice(0, 19) : '—') },
    { key: 'deactivated_at', header: 'Deactivated At', render: (r) => (r.deactivated_at ? String(r.deactivated_at).slice(0, 19) : '—') },
    {
      key: 'actions',
      header: 'Thao tác',
      render: (r) => (
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => void handleIssuePairing(r)}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-brand-blue text-white text-[11px] font-semibold hover:bg-blue-700"
          >
            <KeyRound className="w-3 h-3" /> Mã kích hoạt
          </button>
          <button
            type="button"
            onClick={() => void handleRevokeSessions(r)}
            className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-brand-border text-[11px] font-medium hover:bg-slate-50"
          >
            <ShieldOff className="w-3 h-3" /> Thu hồi phiên
          </button>
          <button
            type="button"
            onClick={() => void handleToggle(r)}
            className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-brand-border text-[11px] font-medium hover:bg-slate-50"
          >
            <Power className="w-3 h-3" /> {r.is_active ? 'Vô hiệu hóa' : 'Mở lại'}
          </button>
          <button
            type="button"
            onClick={() => setDeleteTarget(r)}
            className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-rose-200 text-rose-700 text-[11px] font-medium hover:bg-rose-50"
          >
            <Trash2 className="w-3 h-3" />
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        icon={<Camera className="w-5 h-5" />}
        title="Face Kiosk – Thiết bị & Cấu hình kỹ thuật"
        description="Cấp mã ghép nối một lần cho website Kiosk độc lập (cổng 5174), quản lý phiên thiết bị và cấu hình ngưỡng InsightFace / khung giờ tự động chấm công."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              size="md"
              onClick={() => void loadData()}
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
            >
              Làm mới
            </Button>
            <div className="inline-flex items-center rounded-control border border-brand-border bg-slate-100/80 p-0.5">
              <button
                type="button"
                onClick={() => setTab('devices')}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                  tab === 'devices'
                    ? 'bg-white text-brand-navy shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <Camera className="w-3.5 h-3.5" /> Thiết bị ({devices.length})
              </button>
              <button
                type="button"
                onClick={() => setTab('config')}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                  tab === 'config'
                    ? 'bg-white text-brand-navy shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <SlidersHorizontal className="w-3.5 h-3.5" /> Cấu hình Kiosk
              </button>
            </div>
            {tab === 'devices' ? (
              <Button variant="primary" size="md" leftIcon={<Plus className="w-4 h-4" />} onClick={() => setModalOpen(true)}>
                Thêm thiết bị
              </Button>
            ) : (
              <Button variant="primary" size="md" leftIcon={<Save className="w-4 h-4" />} onClick={() => void handleSaveConfig()}>
                Lưu cấu hình
              </Button>
            )}
          </div>
        }
      />

      {engine && (
        <Alert variant="warning" icon={<ShieldAlert className="w-4 h-4" />}>
          <strong>InsightFace ({engine.model_name} · {engine.embedding_dimension}d · {engine.onnx_provider}):</strong>{' '}
          {engine.ready ? 'Sẵn sàng' : engine.error || 'Chưa tải model'} · {engine.liveness_note}
        </Alert>
      )}

      {loading && <LoadingSkeleton rows={4} />}
      {!loading && error && <ErrorState message={error} onRetry={() => void loadData()} />}
      {!loading && !error && tab === 'devices' && (
        <DataTable columns={columns} data={devices} rowKey={(r) => r.kiosk_device_id} emptyTitle="Chưa có thiết bị Kiosk" />
      )}
      {!loading && !error && tab === 'config' && (
        <Card padding="none" className="divide-y divide-brand-border overflow-hidden">
          {settings.map((s) => {
            const val = draft[s.setting_key] ?? '';
            const isBool = val === 'true' || val === 'false';
            return (
              <div key={s.setting_key} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-slate-50/40 transition-colors">
                <div>
                  <p className="text-xs font-mono font-semibold text-slate-900">{s.setting_key}</p>
                  <p className="text-[11px] text-slate-500 mt-0.5">{s.description}</p>
                </div>
                {isBool ? (
                  <div className="flex items-center gap-2.5 sm:justify-end">
                    <span className="text-[11px] font-medium text-slate-500">
                      {val === 'true' ? 'Đang bật' : 'Đang tắt'}
                    </span>
                    <Toggle
                      checked={val === 'true'}
                      onChange={(checked) => setDraft({ ...draft, [s.setting_key]: checked ? 'true' : 'false' })}
                      aria-label={s.setting_key}
                    />
                  </div>
                ) : (
                  <input
                    value={val}
                    onChange={(e) => setDraft({ ...draft, [s.setting_key]: e.target.value })}
                    className="sm:w-64 h-9 px-3 text-xs rounded-control border border-brand-border bg-white font-mono text-slate-900 focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
                  />
                )}
              </div>
            );
          })}
        </Card>
      )}

      {/* Add Device Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <form onSubmit={handleAddDevice} className="w-full max-w-md rounded-card border border-brand-border bg-white p-6 shadow-xl space-y-3.5 text-xs">
            <div className="flex items-center justify-between pb-2 border-b border-brand-border">
              <h3 className="text-sm font-bold text-slate-900">Đăng ký thiết bị Face Kiosk</h3>
              <button type="button" onClick={() => setModalOpen(false)}><X className="w-4 h-4" /></button>
            </div>
            <div>
              <label className="block font-medium text-slate-700 mb-1">Mã thiết bị *</label>
              <input required value={form.kiosk_device_id} onChange={(e) => setForm({ ...form, kiosk_device_id: e.target.value })} placeholder="VD: KIOSK-HQ-03" className="w-full px-3 py-2 rounded-lg border border-brand-border font-mono" />
            </div>
            <div>
              <label className="block font-medium text-slate-700 mb-1">Tên thiết bị *</label>
              <input required value={form.device_name} onChange={(e) => setForm({ ...form, device_name: e.target.value })} placeholder="Cổng khu B" className="w-full px-3 py-2 rounded-lg border border-brand-border" />
            </div>
            <div>
              <label className="block font-medium text-slate-700 mb-1">Vị trí đặt</label>
              <input value={form.location_name} onChange={(e) => setForm({ ...form, location_name: e.target.value })} placeholder="Sảnh tầng 3" className="w-full px-3 py-2 rounded-lg border border-brand-border" />
            </div>
            <div>
              <label className="block font-medium text-slate-700 mb-1">Chi nhánh</label>
              <input value={form.branch_name} onChange={(e) => setForm({ ...form, branch_name: e.target.value })} placeholder="Trụ sở chính Hà Nội" className="w-full px-3 py-2 rounded-lg border border-brand-border" />
            </div>
            <div className="flex justify-end gap-2 pt-2 border-t border-brand-border">
              <button type="button" onClick={() => setModalOpen(false)} className="px-4 py-2 rounded-lg border border-brand-border">Hủy</button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-brand-blue text-white font-semibold">Đăng ký &amp; Tạo mã</button>
            </div>
          </form>
        </div>
      )}

      {/* One-Time Pairing Code & Admin Provisioning Link Modal */}
      {pairingInfo && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
          <div className="w-full max-w-lg rounded-card border border-brand-border bg-white p-6 shadow-2xl space-y-4 text-xs">
            <div className="flex items-center justify-between border-b border-brand-border pb-3">
              <div className="flex items-center gap-2">
                <KeyRound className="w-4 h-4 text-brand-blue" />
                <h3 className="text-sm font-bold text-slate-900">Kích hoạt Kiosk lần đầu (dành riêng Quản trị viên)</h3>
              </div>
              <button type="button" onClick={() => setPairingInfo(null)}><X className="w-4 h-4" /></button>
            </div>
            <p className="text-slate-600 leading-relaxed">
              Màn hình nhân viên tại Kiosk <strong>không hiển thị form nhập mã</strong>. Quản trị viên mở liên kết kích hoạt một lần bên dưới trên trình duyệt máy Kiosk (hoặc vào <code>/admin-setup</code>) để gắn thiết bị vào <strong>HttpOnly Cookie</strong> bền vững. Mã chỉ dùng <strong>1 lần</strong>, hết hạn sau <strong>{pairingInfo.ttl_minutes} phút</strong>.
            </p>
            <div className="rounded-xl bg-slate-900 text-white p-4 space-y-2 text-center">
              <div className="text-[11px] text-slate-400">Mã thiết bị: <strong className="font-mono text-white">{pairingInfo.kiosk_device_id}</strong></div>
              <div className="font-mono text-2xl font-extrabold tracking-[0.2em] text-emerald-400 select-all">
                {pairingInfo.pairing_code}
              </div>
              <div className="text-[10px] text-slate-400">Hết hạn (UTC): {pairingInfo.expires_at}</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-1.5">
              <div className="text-[11px] font-semibold text-slate-700">Liên kết kích hoạt tự động 1 chạm (truyền mã qua #hash, không ghi server log):</div>
              <div className="font-mono text-[11px] text-slate-600 break-all select-all">
                {getProvisionUrl(pairingInfo)}
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                onClick={copyPairingCode}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-brand-border font-semibold hover:bg-slate-50"
              >
                <Copy className="w-3.5 h-3.5" /> Sao chép mã
              </button>
              <button
                type="button"
                onClick={copyProvisionLink}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-brand-border font-semibold hover:bg-slate-50"
              >
                <Copy className="w-3.5 h-3.5" /> Sao chép liên kết
              </button>
              <a
                href={getProvisionUrl(pairingInfo)}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 text-white font-semibold hover:bg-emerald-700"
              >
                Mở kích hoạt Kiosk
              </a>
              <button
                type="button"
                onClick={() => setPairingInfo(null)}
                className="px-3.5 py-2 rounded-lg bg-brand-navy text-white font-semibold"
              >
                Đóng
              </button>
            </div>
          </div>
        </div>
      )}

      <ConfirmModal
        isOpen={Boolean(deleteTarget)}
        title="Xác nhận xóa thiết bị Kiosk"
        description={
          deleteTarget
            ? `Xóa thiết bị ${deleteTarget.kiosk_device_id} (${deleteTarget.device_name}) sẽ thu hồi ngay mọi phiên Kiosk đang mở. Lịch sử quét cũ vẫn được bảo toàn.`
            : ''
        }
        confirmLabel="Xóa thiết bị"
        cancelLabel="Hủy"
        isDanger
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void handleDeleteDevice()}
      />
    </div>
  );
};

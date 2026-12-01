import React from 'react';
import { RefreshCw, X } from 'lucide-react';
import {
  FaceEngineInfo,
  KioskDeviceInfo,
  KioskRecentSummaryResponse,
  KioskRuntimeConfig,
} from '../types/kiosk';

export type KioskDrawerMode = 'today' | 'settings' | null;

interface KioskDrawerProps {
  mode: KioskDrawerMode;
  device: KioskDeviceInfo;
  engine: FaceEngineInfo;
  config: KioskRuntimeConfig;
  autoScan: boolean;
  previewFps: number;
  recentSummary: KioskRecentSummaryResponse | null;
  recentLoading: boolean;
  recentError: string | null;
  onChangeFps: (fps: number) => void;
  onRefreshRecent: () => void;
  onClose: () => void;
}

function formatShortTime(value: string | null | undefined): string {
  if (!value) return '—';
  const str = String(value);
  return str.length >= 19 ? str.slice(11, 19) : str;
}

function formatShortDate(value: string | null | undefined): string {
  if (!value) return '—';
  const parts = value.slice(0, 10).split('-');
  return parts.length === 3 ? `${parts[2]}/${parts[1]}/${parts[0]}` : value;
}

/**
 * Clean slide-over panel preserving 100% of existing Today History & Device Settings features
 * without cluttering the fullscreen Kiosk terminal workspace.
 */
export const KioskDrawer: React.FC<KioskDrawerProps> = ({
  mode,
  device,
  engine,
  config,
  autoScan,
  previewFps,
  recentSummary,
  recentLoading,
  recentError,
  onChangeFps,
  onRefreshRecent,
  onClose,
}) => {
  if (!mode) return null;

  return (
    <div
      className="kiosk-drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={mode === 'today' ? 'Chấm công hôm nay' : 'Thiết bị & Camera'}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="kiosk-drawer">
        <div className="kiosk-drawer-header">
          <div>
            <h2 style={{ margin: 0, fontSize: 18, fontWeight: 800 }}>
              {mode === 'today' ? 'Chấm công hôm nay' : 'Thông số Thiết bị & Camera'}
            </h2>
            <p style={{ margin: '3px 0 0', fontSize: 12, color: '#CBD5E1' }}>
              {mode === 'today'
                ? `Thiết bị ${device.kiosk_device_id} · Ngày ${formatShortDate(recentSummary?.today)}`
                : 'Cấu hình đồng bộ từ HR Attendance Copilot Backend'}
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            {mode === 'today' && (
              <button
                type="button"
                className="kiosk-icon-btn"
                disabled={recentLoading}
                onClick={onRefreshRecent}
              >
                <RefreshCw size={14} className={recentLoading ? 'animate-spin' : ''} />
                <span>Làm mới</span>
              </button>
            )}
            <button
              type="button"
              className="kiosk-icon-btn"
              onClick={onClose}
              aria-label="Đóng bảng phụ"
            >
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="kiosk-drawer-body">
          {mode === 'today' ? (
            <>
              <div className="ff-stat-grid">
                <article className="ff-stat">
                  <span>Check-in hôm nay</span>
                  <strong>{recentSummary ? recentSummary.check_ins : '—'}</strong>
                </article>
                <article className="ff-stat">
                  <span>Check-out hôm nay</span>
                  <strong>{recentSummary ? recentSummary.check_outs : '—'}</strong>
                </article>
                <article className="ff-stat warn">
                  <span>Thất bại / bị chặn</span>
                  <strong>{recentSummary ? recentSummary.failed_scans : '—'}</strong>
                </article>
              </div>

              {recentError ? (
                <div className="ff-message error">{recentError}</div>
              ) : !recentSummary || recentSummary.recent.length === 0 ? (
                <div
                  style={{
                    padding: '36px 16px',
                    textAlign: 'center',
                    color: '#5a7181',
                    fontSize: 14,
                    border: '1px dashed #dce5ec',
                    borderRadius: 12,
                  }}
                >
                  Chưa có lượt chấm công nào hôm nay trên thiết bị này.
                </div>
              ) : (
                <div className="ff-table-wrap">
                  <table className="ff-table">
                    <thead>
                      <tr>
                        <th>Nhân viên</th>
                        <th>Thời gian</th>
                        <th>Hành động</th>
                        <th>Điểm</th>
                        <th>Trạng thái</th>
                      </tr>
                    </thead>
                    <tbody>
                      {recentSummary.recent.map((row) => (
                        <tr key={row.id}>
                          <td>
                            <strong style={{ display: 'block' }}>
                              {row.full_name || 'Chưa nhận diện'}
                            </strong>
                            <small style={{ color: '#6b8291' }}>
                              {row.employee_id || '—'}
                              {row.department_name ? ` · ${row.department_name}` : ''}
                            </small>
                          </td>
                          <td style={{ fontFamily: 'monospace' }}>{formatShortTime(row.created_at)}</td>
                          <td>
                            {row.action === 'check_in' ? (
                              <span className="ff-badge">CHECK-IN</span>
                            ) : row.action === 'check_out' ? (
                              <span className="ff-badge blue">CHECK-OUT</span>
                            ) : (
                              <span className="ff-badge muted">Không ghi công</span>
                            )}
                          </td>
                          <td style={{ fontFamily: 'monospace' }}>
                            {row.similarity_score !== null && row.similarity_score !== undefined
                              ? row.similarity_score.toFixed(4)
                              : '—'}
                          </td>
                          <td>
                            <span
                              className={`ff-badge ${
                                row.result === 'success'
                                  ? ''
                                  : row.result === 'duplicate'
                                    ? 'warn'
                                    : 'danger'
                              }`}
                            >
                              {row.result === 'success'
                                ? 'Thành công'
                                : row.result === 'duplicate'
                                  ? 'Đã chấm trước đó'
                                  : row.result === 'liveness_failed'
                                    ? 'Chưa đạt Liveness'
                                    : row.result === 'unrecognized'
                                      ? 'Không nhận diện'
                                      : row.result === 'blocked'
                                        ? 'Bị chặn'
                                        : row.result === 'error'
                                          ? 'Lỗi hệ thống'
                                          : row.result}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : (
            <div style={{ display: 'grid', gap: 18 }}>
              <div
                style={{
                  background: '#ffffff',
                  border: '1px solid #dce4ee',
                  borderRadius: 10,
                  padding: '14px 16px',
                }}
              >
                <h3 style={{ margin: '0 0 8px', fontSize: 14, fontWeight: 700, color: '#0f172a' }}>
                  Mô hình &amp; nhận diện
                </h3>
                <div className="ff-setting-row">
                  <span>Model InsightFace</span>
                  <strong>{engine.model_name}</strong>
                </div>
                <div className="ff-setting-row">
                  <span>ONNX Provider</span>
                  <strong>{engine.onnx_provider}</strong>
                </div>
                <div className="ff-setting-row">
                  <span>Ngưỡng cosine áp dụng</span>
                  <strong>
                    {config.similarity_threshold !== undefined
                      ? config.similarity_threshold
                      : 'Theo cấu hình HR'}
                  </strong>
                </div>
                <div className="ff-setting-row">
                  <span>Khoảng cách kết quả thứ hai</span>
                  <strong>
                    {config.second_best_margin !== undefined
                      ? config.second_best_margin
                      : 'Theo cấu hình HR'}
                  </strong>
                </div>
                <div className="ff-setting-row">
                  <span>Khung Check-in</span>
                  <strong>
                    {config.checkin_window_start} – {config.checkin_window_end}
                  </strong>
                </div>
                <div className="ff-setting-row">
                  <span>Check-out sớm nhất</span>
                  <strong>{config.checkout_earliest_time}</strong>
                </div>
                <div className="ff-setting-row">
                  <span>Yêu cầu Liveness</span>
                  <strong>{config.liveness_required ? 'Bắt buộc' : 'Tùy chọn'}</strong>
                </div>
                <div className="ff-setting-row" style={{ borderBottom: 0 }}>
                  <span>Module Liveness</span>
                  <strong>
                    {engine.liveness_implemented
                      ? `2d106det đa khung hình${engine.pad_model_loaded ? ' + PAD ONNX' : ''}`
                      : 'Chưa sẵn sàng'}
                  </strong>
                </div>
              </div>

              <div
                style={{
                  background: '#ffffff',
                  border: '1px solid #dce4ee',
                  borderRadius: 10,
                  padding: '14px 16px',
                }}
              >
                <h3 style={{ margin: '0 0 10px', fontSize: 14, fontWeight: 700, color: '#0f172a' }}>
                  Camera &amp; thông tin thiết bị
                </h3>
                <label
                  style={{
                    display: 'grid',
                    gap: 6,
                    fontSize: 13,
                    fontWeight: 600,
                    color: '#475569',
                    marginBottom: 12,
                  }}
                >
                  Tần suất xem trước khung mặt (FPS)
                  <select
                    aria-label="Tần suất xem trước"
                    value={previewFps}
                    onChange={(e) => onChangeFps(Math.max(1, Math.min(3, Number(e.target.value) || 2)))}
                    style={{
                      padding: '8px 10px',
                      borderRadius: 8,
                      border: '1px solid #c7d3e3',
                      background: '#ffffff',
                      color: '#0f172a',
                    }}
                  >
                    <option value={1}>1 frame/giây</option>
                    <option value={2}>2 frame/giây (Mặc định)</option>
                    <option value={3}>3 frame/giây</option>
                  </select>
                </label>

                <div className="ff-setting-row">
                  <span>Mã thiết bị</span>
                  <strong style={{ fontFamily: 'monospace' }}>{device.kiosk_device_id}</strong>
                </div>
                <div className="ff-setting-row">
                  <span>Tên thiết bị</span>
                  <strong>{device.device_name}</strong>
                </div>
                <div className="ff-setting-row">
                  <span>Chi nhánh / Vị trí</span>
                  <strong>
                    {[device.branch_name, device.location_name].filter(Boolean).join(' · ') || '—'}
                  </strong>
                </div>
                <div className="ff-setting-row" style={{ borderBottom: 0 }}>
                  <span>Chế độ tự động quét</span>
                  <strong>{autoScan ? 'Đang bật' : 'Tạm dừng'}</strong>
                </div>

                <p className="ff-subtext" style={{ marginTop: 12, fontSize: 12 }}>
                  Thiết bị xác thực tự động qua HttpOnly Cookie bền vững (không lưu secret trên trình duyệt).
                  Quản trị viên thu hồi thiết bị trực tiếp tại HR Portal → Face Kiosk → Thiết bị.
                </p>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

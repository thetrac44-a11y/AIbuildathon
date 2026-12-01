import React from 'react';
import {
  AlertTriangle,
  Camera,
  CameraOff,
  CheckCircle2,
  Clock,
  Loader2,
  RefreshCw,
  ScanFace,
  ShieldAlert,
  UserCheck,
  Users,
  WifiOff,
  XCircle,
} from 'lucide-react';
import { LivenessCaptureProgress } from '../hooks/useFaceScan';
import { CameraStatus } from '../hooks/useWebcam';
import {
  FaceEngineInfo,
  KioskPreviewResponse,
  KioskRuntimeConfig,
  KioskScanResponse,
  KioskUiState,
  ScanPipelineStage,
} from '../types/kiosk';

interface AttendanceStatusPanelProps {
  pipelineStage?: ScanPipelineStage;
  uiState: KioskUiState;
  statusMessage: string;
  cameraStatus: CameraStatus;
  lastPreview: KioskPreviewResponse | null;
  lastOutcome: KioskScanResponse | null;
  lastSnapshot: string | null;
  isScanning: boolean;
  livenessProgress?: LivenessCaptureProgress | null;
  autoScan: boolean;
  backendOnline: boolean;
  engine: FaceEngineInfo;
  config: KioskRuntimeConfig;
  onToggleAutoScan: () => void;
  onTriggerManualScan: () => void;
  onRetryConnection: () => void;
  onDismissResult?: () => void;
}

type UnifiedStatusPhase =
  | 'INITIALIZING'
  | 'CAMERA_STOPPED'
  | 'READY'
  | 'PROCESSING'
  | 'SUCCESS'
  | 'SUCCESS_WITH_WARNING'
  | 'DUPLICATE'
  | 'FAILURE';

function formatTime(value: string | null | undefined): string {
  if (!value) return '--:--:--';
  const s = String(value);
  return s.length >= 19 ? s.slice(11, 19) : s;
}

function formatDateVN(value: string | null | undefined): string {
  if (!value) return '--/--/----';
  const datePart = String(value).slice(0, 10);
  const parts = datePart.split('-');
  return parts.length === 3 ? `${parts[2]}/${parts[1]}/${parts[0]}` : datePart;
}

function getInitials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'NV';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export const AttendanceStatusPanel: React.FC<AttendanceStatusPanelProps> = ({
  uiState,
  statusMessage,
  cameraStatus,
  lastPreview,
  lastOutcome,
  lastSnapshot,
  isScanning,
  autoScan,
  backendOnline,
  engine,
  config,
  onToggleAutoScan,
  onTriggerManualScan,
  onRetryConnection,
  onDismissResult,
}) => {
  const detectedFaceCount = cameraStatus === 'ready' ? (lastPreview?.face_count ?? 0) : 0;

  const isBackendConfirmedSuccess =
    uiState === 'recognition_success' &&
    lastOutcome?.status === 'recognition_success' &&
    lastOutcome?.recognized === true &&
    lastOutcome?.result === 'success' &&
    (lastOutcome?.action === 'check_in' || lastOutcome?.action === 'check_out') &&
    Boolean(lastOutcome?.employee);

  const warnings = Array.isArray(lastOutcome?.warnings) ? lastOutcome.warnings : [];
  const needsReview =
    Boolean(lastOutcome?.needs_hr_review) || lastOutcome?.review_status === 'pending_review';
  const hasWarnings = warnings.length > 0 || needsReview;

  // Strictly unified state mapping: INITIALIZING | CAMERA_STOPPED | READY | PROCESSING | SUCCESS | SUCCESS_WITH_WARNING | DUPLICATE | FAILURE
  const phase: UnifiedStatusPhase = (() => {
    if (
      !backendOnline ||
      !engine.ready ||
      uiState === 'backend_disconnected' ||
      uiState === 'attendance_blocked' ||
      uiState === 'device_disabled' ||
      uiState === 'liveness_failed' ||
      uiState === 'liveness_error' ||
      uiState === 'system_error' ||
      uiState === 'camera_insufficient_data' ||
      uiState === 'recognition_failed'
    ) {
      return 'FAILURE';
    }
    if (cameraStatus === 'loading') {
      return 'INITIALIZING';
    }
    if (cameraStatus === 'stopped') {
      return 'CAMERA_STOPPED';
    }
    if (cameraStatus !== 'ready') {
      return 'FAILURE';
    }
    if (
      isScanning ||
      uiState === 'collecting_frames' ||
      uiState === 'liveness_verifying' ||
      uiState === 'processing' ||
      uiState === 'attendance_processing'
    ) {
      return 'PROCESSING';
    }
    if (isBackendConfirmedSuccess) {
      return hasWarnings ? 'SUCCESS_WITH_WARNING' : 'SUCCESS';
    }
    if (uiState === 'attendance_already_completed') {
      return 'DUPLICATE';
    }
    return 'READY';
  })();

  const matchedEmp =
    phase === 'SUCCESS' || phase === 'SUCCESS_WITH_WARNING' || phase === 'DUPLICATE'
      ? lastOutcome?.employee || null
      : null;
  const isCheckIn = lastOutcome?.action === 'check_in';
  const avatarSrc = matchedEmp?.avatar_url || lastSnapshot || null;

  const renderPhaseBadge = () => {
    switch (phase) {
      case 'INITIALIZING':
        return <span className="ff-badge blue">Đang khởi động</span>;
      case 'CAMERA_STOPPED':
        return <span className="ff-badge muted">Tạm dừng</span>;
      case 'READY':
        return <span className="ff-badge muted">Sẵn sàng</span>;
      case 'PROCESSING':
        return <span className="ff-badge blue">Đang xử lý</span>;
      case 'SUCCESS':
        return <span className="ff-badge">{isCheckIn ? 'Check-in' : 'Check-out'}</span>;
      case 'SUCCESS_WITH_WARNING':
        return <span className="ff-badge warn">Đã ghi nhận · Có cảnh báo</span>;
      case 'DUPLICATE':
        return <span className="ff-badge warn">Đã chấm trước đó</span>;
      case 'FAILURE':
        return (
          <span className="ff-badge danger">
            {!backendOnline || uiState === 'backend_disconnected' ? 'Mất kết nối' : 'Cần thử lại'}
          </span>
        );
    }
  };

  const renderMainStatusArea = () => {
    // 0A. INITIALIZING — Calm neutral/info boot state while camera is starting (NEVER red error!)
    if (phase === 'INITIALIZING') {
      return (
        <div
          className="kiosk-state-hero processing"
          role="status"
          aria-live="polite"
          data-testid="kiosk-status-initializing"
        >
          <div className="kiosk-state-icon processing">
            <Loader2 size={26} className="animate-spin" />
          </div>
          <h2 className="kiosk-state-title">Đang khởi động camera...</h2>
          <p className="kiosk-state-desc">
            Hệ thống đang kết nối thiết bị hình ảnh. Vui lòng chờ trong giây lát.
          </p>
        </div>
      );
    }

    // 0B. CAMERA_STOPPED — Calm neutral pause state when camera was intentionally turned off
    if (phase === 'CAMERA_STOPPED') {
      return (
        <div
          className="kiosk-state-hero"
          role="status"
          aria-live="polite"
          data-testid="kiosk-status-stopped"
        >
          <div className="kiosk-state-icon ready">
            <Camera size={26} />
          </div>
          <h2 className="kiosk-state-title">Camera đang tạm tắt</h2>
          <p className="kiosk-state-desc">
            Nhấn &ldquo;Bật camera&rdquo; ở thanh công cụ phía trên để tiếp tục chấm công.
          </p>
        </div>
      );
    }

    // E. FAILURE (Offline, Camera off/denied, Liveness failed, Unrecognized, System error)
    if (phase === 'FAILURE') {
      const isOffline = !backendOnline || uiState === 'backend_disconnected';
      const isCameraErr = !isOffline && engine.ready && cameraStatus !== 'ready';
      const isLivenessFail = !isOffline && !isCameraErr && uiState === 'liveness_failed';
      const isUnrecognized = !isOffline && !isCameraErr && uiState === 'recognition_failed';
      const isCameraInsufficient = !isOffline && !isCameraErr && uiState === 'camera_insufficient_data';
      const isSystemErr =
        !isOffline &&
        !isCameraErr &&
        (uiState === 'liveness_error' || uiState === 'system_error' || !engine.ready);

      const title = isOffline
        ? 'Mất kết nối máy chủ'
        : isCameraErr
          ? 'Camera chưa sẵn sàng'
          : isLivenessFail
            ? 'Xác minh khuôn mặt chưa đạt'
            : isUnrecognized
              ? 'Không nhận diện được khuôn mặt'
              : isCameraInsufficient
                ? 'Chưa thu đủ hình ảnh khuôn mặt'
                : isSystemErr
                  ? 'Không thể xử lý lúc này'
                  : 'Không thể chấm công';

      const description = isOffline
        ? statusMessage ||
          'Không thể kết nối tới máy chủ chấm công. Hệ thống sẽ không ghi nhận ngoại tuyến và đang tự động thử kết nối lại.'
        : isCameraErr
          ? statusMessage || 'Vui lòng kiểm tra kết nối webcam hoặc cấp quyền camera trên trình duyệt.'
          : isLivenessFail
            ? 'Không thể xác minh người thật trước camera. Vui lòng nhìn thẳng vào camera và thử lại.'
            : isUnrecognized
              ? 'Không tìm thấy thông tin nhân viên phù hợp. Vui lòng tháo khẩu trang, đảm bảo đủ ánh sáng và thử lại.'
              : isCameraInsufficient
                ? 'Vui lòng giữ nguyên khuôn mặt trong khung hình và thử lại.'
                : uiState === 'liveness_error'
                  ? 'Không thể thực hiện xác minh. Vui lòng liên hệ quản trị viên.'
                  : statusMessage || 'Đã xảy ra sự cố hệ thống. Vui lòng thử lại sau giây lát.';

      return (
        <div className="kiosk-state-hero error" role="alert" data-testid="kiosk-status-failure">
          <div className="kiosk-state-icon error">
            {isOffline ? (
              <WifiOff size={26} />
            ) : isCameraErr ? (
              <CameraOff size={26} />
            ) : isLivenessFail ? (
              <ShieldAlert size={26} />
            ) : (
              <XCircle size={26} />
            )}
          </div>
          <h2 className="kiosk-state-title">{title}</h2>
          <p className="kiosk-state-desc">{description}</p>

          {(isUnrecognized || isLivenessFail) && (
            <div className="kiosk-tips-list">
              <div className="kiosk-tip-row">
                <span>Nhìn thẳng vào camera, không đeo khẩu trang hoặc kính râm.</span>
              </div>
              <div className="kiosk-tip-row">
                <span>Đảm bảo khuôn mặt đủ ánh sáng và chỉ có một người trong khung hình.</span>
              </div>
            </div>
          )}

          {isOffline && (
            <button
              type="button"
              className="ff-btn"
              onClick={onRetryConnection}
              style={{ marginTop: 14 }}
            >
              <RefreshCw size={14} />
              <span>Thử kết nối lại</span>
            </button>
          )}
        </div>
      );
    }

    // B. PROCESSING — Single unified calm state (ZERO 4-step technical messages!)
    if (phase === 'PROCESSING') {
      return (
        <div
          className="kiosk-state-hero processing"
          role="status"
          aria-live="polite"
          data-testid="kiosk-status-processing"
        >
          <div className="kiosk-state-icon processing">
            <Loader2 size={26} className="animate-spin" />
          </div>
          <h2 className="kiosk-state-title">Đang nhận diện khuôn mặt...</h2>
          <p className="kiosk-state-desc">Vui lòng giữ khuôn mặt trong khung hình.</p>
        </div>
      );
    }

    // C & D. SUCCESS / SUCCESS_WITH_WARNING — Single main confirmed attendance receipt
    if ((phase === 'SUCCESS' || phase === 'SUCCESS_WITH_WARNING') && matchedEmp && lastOutcome) {
      const eventTime = formatTime(
        (isCheckIn ? lastOutcome.attendance?.check_in : lastOutcome.attendance?.check_out) ||
          lastOutcome.server_time
      );
      const eventDate = formatDateVN(lastOutcome.attendance?.work_date || lastOutcome.server_time);
      const evalFailed = lastOutcome.warning_evaluation_status === 'failed';

      return (
        <div
          className="kiosk-state-hero success"
          role="status"
          aria-live="assertive"
          data-testid={
            phase === 'SUCCESS_WITH_WARNING'
              ? 'kiosk-status-success-warning'
              : 'kiosk-status-success'
          }
        >
          <div className="kiosk-success-banner">
            <span className="kiosk-success-banner-title">
              <CheckCircle2 size={17} />
              <span>CHẤM CÔNG THÀNH CÔNG</span>
            </span>
            <span className={`ff-badge ${isCheckIn ? '' : 'blue'}`}>
              {isCheckIn ? 'Check-in' : 'Check-out'}
            </span>
          </div>

          <div className="kiosk-success-body">
            <div className="kiosk-emp-row">
              {avatarSrc ? (
                <img
                  src={avatarSrc}
                  alt={`Ảnh nhân viên ${matchedEmp.full_name}`}
                  className="kiosk-emp-avatar"
                />
              ) : (
                <div className="kiosk-emp-avatar" aria-hidden="true">
                  {getInitials(matchedEmp.full_name)}
                </div>
              )}
              <div style={{ minWidth: 0 }}>
                <h2 className="kiosk-emp-name">{matchedEmp.full_name}</h2>
                <p className="kiosk-emp-meta" style={{ fontFamily: 'monospace', fontWeight: 600 }}>
                  Mã NV: {matchedEmp.employee_id}
                </p>
                <p className="kiosk-emp-meta">{matchedEmp.department_name}</p>
              </div>
            </div>

            <div className="kiosk-detail-grid">
              <div className="kiosk-detail-item">
                <span>Loại sự kiện</span>
                <strong>{isCheckIn ? 'Check-in (Vào ca)' : 'Check-out (Ra ca)'}</strong>
              </div>
              <div className="kiosk-detail-item">
                <span>Thời gian chấm công</span>
                <strong className="mono">{eventTime}</strong>
              </div>
              <div className="kiosk-detail-item">
                <span>Ngày chấm công</span>
                <strong className="mono">{eventDate}</strong>
              </div>
              <div className="kiosk-detail-item">
                <span>Trạng thái</span>
                <strong style={{ color: '#15803d' }}>Đã ghi nhận</strong>
              </div>
            </div>

            {phase === 'SUCCESS_WITH_WARNING' && (
              <div className="kiosk-warning-box" data-testid="kiosk-attendance-warnings">
                <div className="kiosk-warning-box-title">
                  <AlertTriangle size={14} style={{ flex: 'none' }} />
                  <span>Cảnh báo cần lưu ý (chấm công vẫn đã được ghi nhận)</span>
                </div>

                {needsReview && (
                  <div style={{ marginBottom: warnings.length > 0 ? 6 : 0 }}>
                    <span className="ff-badge warn" data-testid="kiosk-pending-review-badge">
                      Chờ HR/Manager xem xét
                    </span>
                  </div>
                )}

                {warnings.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                    {warnings.map((w, idx) => (
                      <div key={`${w.rule_code}-${w.anomaly_id ?? idx}`} className="kiosk-warning-item">
                        <span className="kiosk-warning-code">{w.rule_code}</span>
                        <span>{w.message}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {evalFailed && warnings.length === 0 && (
              <p style={{ margin: 0, fontSize: 12, color: '#b45309' }}>
                Chấm công đã được ghi nhận; bộ phận nhân sự sẽ đối soát bổ sung nếu cần.
              </p>
            )}

            {onDismissResult && (
              <button
                type="button"
                className="kiosk-link-btn"
                onClick={onDismissResult}
                style={{ alignSelf: 'flex-end' }}
              >
                Sẵn sàng lượt tiếp theo
              </button>
            )}
          </div>
        </div>
      );
    }

    // DUPLICATE — Calm notice when employee already checked in/out
    if (phase === 'DUPLICATE') {
      const prevTime =
        lastOutcome?.attendance?.check_out ||
        lastOutcome?.attendance?.check_in ||
        null;

      return (
        <div
          className="kiosk-state-hero duplicate"
          role="status"
          aria-live="polite"
          data-testid="kiosk-status-duplicate"
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 7, color: '#b45309', marginBottom: 10 }}>
            <Clock size={17} />
            <strong style={{ fontSize: 13.5, letterSpacing: '0.03em' }}>ĐÃ CHẤM CÔNG TRƯỚC ĐÓ</strong>
          </div>

          {matchedEmp && (
            <div className="kiosk-emp-row" style={{ marginBottom: 10 }}>
              <div className="kiosk-emp-avatar" style={{ width: 46, height: 46, fontSize: 16 }}>
                {getInitials(matchedEmp.full_name)}
              </div>
              <div style={{ minWidth: 0 }}>
                <h2 className="kiosk-emp-name" style={{ fontSize: 16 }}>
                  {matchedEmp.full_name}
                </h2>
                <p className="kiosk-emp-meta" style={{ fontFamily: 'monospace' }}>
                  {matchedEmp.employee_id} · {matchedEmp.department_name}
                </p>
              </div>
            </div>
          )}

          {prevTime && (
            <p style={{ margin: '0 0 6px', fontSize: 13, color: '#78350f' }}>
              Lần chấm gần nhất: <strong style={{ fontFamily: 'monospace' }}>{formatTime(prevTime)}</strong>
            </p>
          )}
          <p className="kiosk-state-desc" style={{ color: '#78350f', maxWidth: 'none' }}>
            {statusMessage}
          </p>
        </div>
      );
    }

    // A. READY — Clean default state (with clear guidance if multiple faces are detected)
    const isMultipleFaces = detectedFaceCount > 1 || uiState === 'multiple_faces';
    return (
      <div
        className={`kiosk-state-hero ${isMultipleFaces ? 'error' : ''}`}
        role="status"
        aria-live="polite"
        data-testid="kiosk-status-ready"
      >
        <div className={`kiosk-state-icon ${isMultipleFaces ? 'error' : 'ready'}`}>
          {isMultipleFaces ? <Users size={26} /> : <UserCheck size={26} />}
        </div>
        <h2 className="kiosk-state-title">
          {isMultipleFaces ? 'Phát hiện nhiều khuôn mặt' : 'Sẵn sàng chấm công'}
        </h2>
        <p className="kiosk-state-desc">
          {isMultipleFaces
            ? 'Vui lòng chỉ để một nhân viên đứng trước camera tại một thời điểm.'
            : 'Vui lòng nhìn vào camera để chấm công.'}
        </p>
      </div>
    );
  };

  return (
    <aside className="kiosk-status-panel" aria-label="Khu vực trạng thái chấm công">
      <div className="kiosk-status-header">
        <span className="kiosk-status-header-label">Trạng thái chấm công</span>
        {renderPhaseBadge()}
      </div>

      <div className="kiosk-status-content">
        {renderMainStatusArea()}

        {/* Section 6: Compact Enterprise Device Info Cards */}
        <div className="kiosk-info-grid" aria-label="Thông tin thiết bị chấm công">
          <div className="kiosk-info-cell">
            <span>Chế độ quét</span>
            <strong>{autoScan ? 'Tự động' : 'Thủ công'}</strong>
          </div>
          <div className="kiosk-info-cell">
            <span>Khung Check-in</span>
            <strong>
              {config.checkin_window_start}–{config.checkin_window_end}
            </strong>
          </div>
          <div className="kiosk-info-cell">
            <span>Check-out sớm nhất</span>
            <strong>{config.checkout_earliest_time}</strong>
          </div>
          <div className="kiosk-info-cell">
            <span>Mô hình nhận diện</span>
            <strong>InsightFace {engine.model_name}</strong>
          </div>
        </div>
      </div>

      {/* Bottom Mode Switch / Manual Trigger Dock */}
      <div className="kiosk-control-dock">
        {autoScan ? (
          <div className="kiosk-autoscan-strip">
            <span>Chế độ quét tự động đang bật</span>
            <button type="button" className="kiosk-link-btn" onClick={onToggleAutoScan}>
              Thủ công
            </button>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <button
              type="button"
              className="ff-btn primary full"
              disabled={isScanning || cameraStatus !== 'ready' || !engine.ready || !backendOnline}
              onClick={onTriggerManualScan}
            >
              <ScanFace size={17} />
              <span>{isScanning ? 'Đang nhận diện khuôn mặt...' : 'Nhận diện & Chấm công'}</span>
            </button>
            <button type="button" className="kiosk-link-btn" onClick={onToggleAutoScan}>
              Bật chế độ tự động
            </button>
          </div>
        )}
      </div>
    </aside>
  );
};

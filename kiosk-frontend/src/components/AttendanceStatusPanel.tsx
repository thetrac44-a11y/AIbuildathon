import React from 'react';
import {
  AlertTriangle,
  CameraOff,
  CheckCircle2,
  Clock,
  Database,
  Eye,
  Focus,
  RefreshCw,
  ScanFace,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Sun,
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
}

type PanelPhase =
  | 'WAITING'
  | 'DETECTING'
  | 'COLLECTING_FRAMES'
  | 'LIVENESS_VERIFYING'
  | 'VERIFYING'
  | 'ATTENDANCE_PROCESSING'
  | 'SUCCESS'
  | 'LIVENESS_FAILED'
  | 'UNKNOWN'
  | 'DUPLICATE'
  | 'ERROR';

function formatTime(value: string | null | undefined): string {
  if (!value) return '--:--:--';
  const s = String(value);
  return s.length >= 19 ? s.slice(11, 19) : s;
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
  livenessProgress = null,
  autoScan,
  backendOnline,
  engine,
  config,
  onToggleAutoScan,
  onTriggerManualScan,
  onRetryConnection,
}) => {
  const detectedFaceCount = cameraStatus === 'ready' ? (lastPreview?.face_count ?? 0) : 0;
  const primaryFace = lastPreview?.faces?.[0];

  const isBackendConfirmedSuccess =
    uiState === 'recognition_success' &&
    lastOutcome?.status === 'recognition_success' &&
    lastOutcome?.recognized === true &&
    lastOutcome?.result === 'success' &&
    (lastOutcome?.action === 'check_in' || lastOutcome?.action === 'check_out') &&
    Boolean(lastOutcome?.employee);

  // Derive panel phase strictly from backend/camera/preview/liveness state
  // NEVER let backend_disconnected, system_error, or camera_insufficient_data fall back to DETECTING!
  const phase: PanelPhase = (() => {
    if (
      !backendOnline ||
      !engine.ready ||
      cameraStatus !== 'ready' ||
      uiState === 'backend_disconnected' ||
      uiState === 'attendance_blocked' ||
      uiState === 'device_disabled' ||
      uiState === 'liveness_error' ||
      uiState === 'system_error' ||
      uiState === 'camera_insufficient_data'
    ) {
      return 'ERROR';
    }
    if (uiState === 'collecting_frames') return 'COLLECTING_FRAMES';
    if (uiState === 'liveness_verifying') return 'LIVENESS_VERIFYING';
    if (uiState === 'processing') return 'VERIFYING';
    if (uiState === 'attendance_processing') return 'ATTENDANCE_PROCESSING';
    if (isBackendConfirmedSuccess) return 'SUCCESS';
    if (uiState === 'liveness_failed') return 'LIVENESS_FAILED';
    if (uiState === 'attendance_already_completed') return 'DUPLICATE';
    if (uiState === 'recognition_failed') return 'UNKNOWN';
    if (uiState === 'multiple_faces' || detectedFaceCount > 0) return 'DETECTING';
    return 'WAITING';
  })();

  const matchedEmp =
    phase === 'SUCCESS' || phase === 'DUPLICATE' || (phase === 'ERROR' && uiState === 'attendance_blocked')
      ? lastOutcome?.employee || null
      : null;
  const isCheckIn = lastOutcome?.action === 'check_in';
  const avatarSrc = matchedEmp?.avatar_url || lastSnapshot || null;

  const renderPhaseBadge = () => {
    switch (phase) {
      case 'WAITING':
        return <span className="ff-badge">Sẵn sàng</span>;
      case 'DETECTING':
        return detectedFaceCount > 1 ? (
          <span className="ff-badge danger">Nhiều khuôn mặt</span>
        ) : primaryFace?.quality_ok ? (
          <span className="ff-badge">Đạt chất lượng</span>
        ) : (
          <span className="ff-badge warn">Cần điều chỉnh</span>
        );
      case 'COLLECTING_FRAMES':
        return <span className="ff-badge blue">Thu dữ liệu camera</span>;
      case 'LIVENESS_VERIFYING':
        return <span className="ff-badge blue">Xác minh người thật</span>;
      case 'VERIFYING':
        return <span className="ff-badge blue">Đang nhận diện</span>;
      case 'ATTENDANCE_PROCESSING':
        return <span className="ff-badge blue">Đang xử lý chấm công</span>;
      case 'SUCCESS':
        return (
          <span className={`ff-badge ${isCheckIn ? '' : 'blue'}`}>
            {isCheckIn ? 'CHECK-IN' : 'CHECK-OUT'}
          </span>
        );
      case 'LIVENESS_FAILED':
        return <span className="ff-badge danger">Không đạt Liveness</span>;
      case 'UNKNOWN':
        return <span className="ff-badge danger">Không tìm thấy NV</span>;
      case 'DUPLICATE':
        return <span className="ff-badge warn">Đã chấm trước đó</span>;
      case 'ERROR':
        return (
          <span className="ff-badge danger">
            {!backendOnline || uiState === 'backend_disconnected'
              ? 'Mất kết nối'
              : uiState === 'camera_insufficient_data'
                ? 'Thiếu dữ liệu'
                : uiState === 'liveness_error' || uiState === 'system_error'
                  ? 'Lỗi hệ thống'
                  : 'Cần xử lý'}
          </span>
        );
    }
  };

  const renderHero = () => {
    // G. ERROR (Backend offline/timeout, Camera error, Insufficient camera data, System error, or Policy blocked)
    if (phase === 'ERROR') {
      const isOffline = !backendOnline || uiState === 'backend_disconnected';
      const isCameraErr = !isOffline && engine.ready && cameraStatus !== 'ready';
      const isCameraInsufficient = !isOffline && engine.ready && cameraStatus === 'ready' && uiState === 'camera_insufficient_data';
      const isLivenessSysErr = !isOffline && engine.ready && cameraStatus === 'ready' && uiState === 'liveness_error';
      const isSystemErr = !isOffline && engine.ready && cameraStatus === 'ready' && uiState === 'system_error';

      const title = isOffline
        ? 'Không kết nối được Backend'
        : isCameraErr
          ? 'Camera chưa sẵn sàng'
          : isCameraInsufficient
            ? 'Không đủ dữ liệu camera'
            : !engine.ready
              ? 'Mô hình chưa sẵn sàng'
              : isLivenessSysErr || isSystemErr
                ? 'Lỗi xử lý hệ thống'
                : 'Không thể ghi nhận dữ liệu';

      const guidance = isOffline
        ? statusMessage ||
          'Không kết nối được Backend. Hệ thống sẽ không ghi nhận chấm công ngoại tuyến và tự động thử lại.'
        : isCameraErr
          ? statusMessage || 'Vui lòng kiểm tra kết nối webcam hoặc cấp quyền camera trên trình duyệt.'
          : isCameraInsufficient
            ? statusMessage || 'Không đủ dữ liệu camera. Vui lòng giữ nguyên khuôn mặt trước camera và thử lại.'
            : isLivenessSysErr
              ? 'Không thể thực hiện xác minh. Vui lòng liên hệ quản trị viên.'
              : isSystemErr
                ? statusMessage || 'Lỗi xử lý hệ thống. Vui lòng thử lại hoặc liên hệ quản trị viên.'
                : statusMessage;

      return (
        <div className="kiosk-state-hero error" role="alert">
          <div className="kiosk-state-icon error">
            {isOffline ? <WifiOff size={30} /> : isCameraErr ? <CameraOff size={30} /> : <AlertTriangle size={30} />}
          </div>
          <h2 className="kiosk-state-title">{title}</h2>
          <p className="kiosk-state-desc">{guidance}</p>

          {matchedEmp && !isOffline && !isCameraErr && (
            <div className="kiosk-tip-row" style={{ marginTop: 12, width: '100%' }}>
              <Users size={14} color="#fbbf24" style={{ flex: 'none' }} />
              <span>
                Nhận diện: <strong>{matchedEmp.full_name}</strong> ({matchedEmp.employee_id})
              </span>
            </div>
          )}

          <div style={{ marginTop: 12 }}>
            <span className="kiosk-db-badge danger">
              <Database size={13} />
              <span>
                {isOffline
                  ? 'Không ghi nhận chấm công ngoại tuyến'
                  : isCameraErr
                    ? 'Chưa thể quét khi camera tắt'
                    : 'Chưa ghi nhận vào HR Database'}
              </span>
            </span>
          </div>

          {isOffline && (
            <button
              type="button"
              className="ff-btn"
              onClick={onRetryConnection}
              style={{ marginTop: 14, minHeight: 38, fontSize: 13 }}
            >
              <RefreshCw size={14} />
              <span>Thử kết nối lại ngay</span>
            </button>
          )}
        </div>
      );
    }

    // C0. COLLECTING_FRAMES — Multi-frame burst capture strictly in RAM
    if (phase === 'COLLECTING_FRAMES') {
      const captured = livenessProgress?.captured ?? 1;
      const total = livenessProgress?.total ?? 4;
      return (
        <div className="kiosk-state-hero verifying" role="status" aria-live="polite">
          <div className="kiosk-verify-orb" aria-hidden="true">
            <div className="kiosk-verify-ring-outer" />
            <div className="kiosk-verify-ring-inner" />
            <div className="kiosk-verify-core">
              <Eye size={26} />
            </div>
          </div>
          <h2 className="kiosk-state-title">Đang thu thập dữ liệu camera</h2>
          <p className="kiosk-state-desc">
            Đang xác minh. Vui lòng chớp mắt hoặc chuyển động đầu nhẹ.
          </p>
          <div
            style={{
              marginTop: 10,
              display: 'inline-flex',
              alignItems: 'center',
              gap: 8,
              padding: '5px 12px',
              borderRadius: 999,
              background: 'rgba(56, 189, 248, 0.12)',
              border: '1px solid rgba(56, 189, 248, 0.35)',
              color: '#bae6fd',
              fontSize: 12,
              fontWeight: 700,
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            <span>Thu mẫu xác minh: {captured}/{total} khung hình</span>
          </div>
        </div>
      );
    }

    // C1. LIVENESS_VERIFYING — Active server-side 2d106det Liveness verification BEFORE recognition
    if (phase === 'LIVENESS_VERIFYING') {
      return (
        <div className="kiosk-state-hero verifying" role="status" aria-live="polite">
          <div className="kiosk-verify-orb" aria-hidden="true">
            <div className="kiosk-verify-ring-outer" />
            <div className="kiosk-verify-ring-inner" />
            <div className="kiosk-verify-core">
              <Eye size={26} />
            </div>
          </div>
          <h2 className="kiosk-state-title">Đang xác minh người thật</h2>
          <p className="kiosk-state-desc">
            Đang xác minh người thật qua hệ thống Liveness 2d106det...
          </p>
          <div className="kiosk-verify-bars" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
        </div>
      );
    }

    // C2. VERIFYING — Face Recognition (NEVER shows employee info prematurely!)
    if (phase === 'VERIFYING') {
      return (
        <div className="kiosk-state-hero verifying" role="status" aria-live="polite">
          <div className="kiosk-verify-orb" aria-hidden="true">
            <div className="kiosk-verify-ring-outer" />
            <div className="kiosk-verify-ring-inner" />
            <div className="kiosk-verify-core">
              <ScanFace size={26} />
            </div>
          </div>
          <h2 className="kiosk-state-title">Đang xác minh danh tính...</h2>
          <p className="kiosk-state-desc">
            Đang nhận diện nhân viên... Vui lòng giữ nguyên vị trí.
          </p>
          <div className="kiosk-verify-bars" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
        </div>
      );
    }

    // C3. ATTENDANCE_PROCESSING — Checking shift policy & saving to HR Database
    if (phase === 'ATTENDANCE_PROCESSING') {
      return (
        <div className="kiosk-state-hero verifying" role="status" aria-live="polite">
          <div className="kiosk-verify-orb" aria-hidden="true">
            <div className="kiosk-verify-ring-outer" />
            <div className="kiosk-verify-ring-inner" />
            <div className="kiosk-verify-core">
              <Database size={24} />
            </div>
          </div>
          <h2 className="kiosk-state-title">Đang xử lý chấm công</h2>
          <p className="kiosk-state-desc">
            Đang đối chiếu quy tắc ca làm và ghi nhận chấm công vào HR Database...
          </p>
          <div className="kiosk-verify-bars" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
        </div>
      );
    }

    // D. SUCCESS — All 7 Required Fields (ONLY after Backend confirms Attendance saved!)
    if (phase === 'SUCCESS' && matchedEmp && lastOutcome) {
      return (
        <div
          className={`kiosk-state-hero ${isCheckIn ? 'success-in' : 'success-out'}`}
          role="status"
          aria-live="assertive"
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                fontSize: 12,
                fontWeight: 800,
                letterSpacing: '0.06em',
                color: isCheckIn ? '#6ee7b7' : '#7dd3fc',
              }}
            >
              <CheckCircle2 size={16} />
              {isCheckIn ? 'CHẤM CÔNG VÀO THÀNH CÔNG' : 'CHẤM CÔNG RA THÀNH CÔNG'}
            </span>
          </div>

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
              <p className="kiosk-emp-meta" style={{ fontFamily: 'monospace', fontWeight: 700 }}>
                Mã NV: {matchedEmp.employee_id}
              </p>
              <p className="kiosk-emp-meta">Phòng ban: {matchedEmp.department_name}</p>
            </div>
          </div>

          <div className="kiosk-time-strip">
            <div>
              <span style={{ display: 'block', fontSize: 11, color: '#9cb6c7', fontWeight: 700 }}>
                {isCheckIn ? 'THỜI GIAN CHECK-IN' : 'THỜI GIAN CHECK-OUT'}
              </span>
              <span className="kiosk-time-value">{formatTime(lastOutcome.server_time)}</span>
            </div>
            <span className={`ff-badge ${isCheckIn ? '' : 'blue'}`} style={{ fontSize: 12, padding: '6px 12px' }}>
              {isCheckIn ? 'CHECK-IN' : 'CHECK-OUT'}
            </span>
          </div>

          <div
            style={{
              marginTop: 10,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 8,
              flexWrap: 'wrap',
            }}
          >
            <span className="kiosk-db-badge">
              <Database size={13} />
              <span>Đã lưu vào HR Database</span>
            </span>
            {lastOutcome.liveness?.status === 'live' && (
              <span className="kiosk-db-badge" style={{ borderColor: 'rgba(56, 189, 248, 0.35)', color: '#bae6fd' }}>
                <ShieldCheck size={13} />
                <span>
                  Người thật
                  {typeof lastOutcome.liveness.score === 'number'
                    ? ` (${Math.round(lastOutcome.liveness.score * 100)}%)`
                    : ''}
                </span>
              </span>
            )}
            {lastOutcome.attendance?.id && (
              <span style={{ fontSize: 11, color: '#9cb6c7', fontFamily: 'monospace' }}>
                Bản ghi #{lastOutcome.attendance.id}
              </span>
            )}
          </div>

          <div className="kiosk-progress-bar" aria-hidden="true">
            <div style={{ background: isCheckIn ? '#34d399' : '#38bdf8' }} />
          </div>
        </div>
      );
    }

    // F. DUPLICATE (Already checked in/out — displays prior punch time & confirms NO duplicate record written)
    if (phase === 'DUPLICATE') {
      const prevTime =
        lastOutcome?.attendance?.check_out ||
        lastOutcome?.attendance?.check_in ||
        null;

      return (
        <div className="kiosk-state-hero duplicate" role="status" aria-live="polite">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#fde68a' }}>
            <Clock size={18} />
            <strong style={{ fontSize: 13, letterSpacing: '0.05em' }}>ĐÃ CHẤM CÔNG TRƯỚC ĐÓ</strong>
          </div>

          {matchedEmp && (
            <div className="kiosk-emp-row" style={{ margin: '12px 0 8px' }}>
              {avatarSrc ? (
                <img
                  src={avatarSrc}
                  alt={`Ảnh nhân viên ${matchedEmp.full_name}`}
                  className="kiosk-emp-avatar"
                  style={{ width: 58, height: 58 }}
                />
              ) : (
                <div className="kiosk-emp-avatar" style={{ width: 58, height: 58, fontSize: 18 }}>
                  {getInitials(matchedEmp.full_name)}
                </div>
              )}
              <div style={{ minWidth: 0 }}>
                <h2 className="kiosk-emp-name" style={{ fontSize: 18 }}>
                  {matchedEmp.full_name}
                </h2>
                <p className="kiosk-emp-meta" style={{ fontFamily: 'monospace', fontWeight: 700 }}>
                  {matchedEmp.employee_id} · {matchedEmp.department_name}
                </p>
              </div>
            </div>
          )}

          {prevTime && (
            <div className="kiosk-time-strip" style={{ marginBottom: 10 }}>
              <span style={{ fontSize: 12, color: '#cbdce6', fontWeight: 600 }}>Thời gian chấm công trước</span>
              <span className="kiosk-time-value" style={{ fontSize: 19 }}>
                {formatTime(prevTime)}
              </span>
            </div>
          )}

          <p className="kiosk-state-desc" style={{ color: '#fef3c7', maxWidth: 'none', marginBottom: 10 }}>
            {statusMessage}
          </p>

          <div>
            <span className="kiosk-db-badge warn">
              <Database size={13} />
              <span>Không tạo bản ghi chấm công trùng</span>
            </span>
          </div>
        </div>
      );
    }

    // E0. LIVENESS_FAILED — Anti-spoof rejected (static photo, phone glare, rigid motion, etc.)
    if (phase === 'LIVENESS_FAILED') {
      const detailReason =
        statusMessage &&
        statusMessage !==
          'Không thể xác minh người thật. Vui lòng nhìn trực tiếp vào camera và thử lại.'
          ? statusMessage
          : null;

      return (
        <div className="kiosk-state-hero error" role="alert" aria-live="assertive">
          <div className="kiosk-state-icon error">
            <ShieldAlert size={32} />
          </div>
          <h2 className="kiosk-state-title">Không vượt qua xác minh Liveness</h2>
          <p className="kiosk-state-desc">
            Không thể xác minh người thật. Vui lòng nhìn trực tiếp vào camera và thử lại.
          </p>

          {detailReason && (
            <div className="kiosk-tips-list">
              <div className="kiosk-tip-row">
                <Eye size={14} color="#fbbf24" style={{ flex: 'none' }} />
                <span>{detailReason}</span>
              </div>
            </div>
          )}

          <div style={{ marginTop: 12 }}>
            <span className="kiosk-db-badge danger">
              <Database size={13} />
              <span>Chưa ghi nhận vào HR Database</span>
            </span>
          </div>
        </div>
      );
    }

    // E. UNKNOWN (Unrecognized face — helpful adjustment tips, NEVER displays another employee's info!)
    if (phase === 'UNKNOWN') {
      return (
        <div className="kiosk-state-hero error" role="status" aria-live="polite">
          <div className="kiosk-state-icon error">
            <XCircle size={32} />
          </div>
          <h2 className="kiosk-state-title">Không nhận diện được</h2>
          <p className="kiosk-state-desc">
            Không tìm thấy nhân viên phù hợp với khuôn mặt hoặc chưa đăng ký tại HR Portal.
          </p>

          <div className="kiosk-tips-list">
            <div className="kiosk-tip-row">
              <Focus size={14} color="#f87171" style={{ flex: 'none' }} />
              <span>Nhìn thẳng vào tâm camera, tháo khẩu trang / kính râm</span>
            </div>
            <div className="kiosk-tip-row">
              <Sun size={14} color="#fbbf24" style={{ flex: 'none' }} />
              <span>
                Đảm bảo ánh sáng rõ mặt{autoScan ? ' — hệ thống tự động thử lại' : ''}
              </span>
            </div>
          </div>
        </div>
      );
    }

    // B. DETECTING (Face detected in live preview — evaluating quality & guiding position)
    if (phase === 'DETECTING') {
      const isMultiple = detectedFaceCount > 1;
      const isGood = !isMultiple && Boolean(primaryFace?.quality_ok);
      const toneClass = isMultiple ? 'detecting-err' : isGood ? 'detecting-ok' : 'detecting-warn';
      const iconClass = isMultiple ? 'error' : isGood ? 'waiting' : 'warn';

      return (
        <div className={`kiosk-state-hero ${toneClass}`} role="status" aria-live="polite">
          <div className={`kiosk-state-icon ${iconClass}`}>
            {isMultiple ? <Users size={30} /> : <Focus size={30} />}
          </div>
          <h2 className="kiosk-state-title">
            {isMultiple ? 'Phát hiện nhiều khuôn mặt' : 'Đang phát hiện khuôn mặt'}
          </h2>
          <p className="kiosk-state-desc">
            {isMultiple
              ? 'Chỉ để một nhân viên đứng trước camera tại một thời điểm.'
              : isGood
                ? autoScan
                  ? 'Đã phát hiện khuôn mặt. Chuẩn bị xác minh...'
                  : 'Đã phát hiện khuôn mặt. Nhấn nút bên dưới để xác minh và chấm công.'
                : lastPreview?.guidance || 'Vui lòng điều chỉnh vị trí nhìn thẳng và đủ ánh sáng.'}
          </p>
        </div>
      );
    }

    // A. WAITING (Default welcoming idle state)
    return (
      <div className="kiosk-state-hero" role="status" aria-live="polite">
        <div className="kiosk-state-icon waiting">
          <ScanFace size={34} />
        </div>
        <h2 className="kiosk-state-title">Xin chào!</h2>
        <p className="kiosk-state-desc">
          Vui lòng nhìn thẳng vào camera
          {autoScan ? ' — hệ thống sẽ tự động nhận diện và chấm công.' : ' và nhấn nút quét bên dưới.'}
        </p>
      </div>
    );
  };

  return (
    <aside className="kiosk-status-panel" aria-label="Bảng trạng thái chấm công">
      <div className="kiosk-status-header">
        <span className="kiosk-status-header-label">Trạng thái chấm công</span>
        {renderPhaseBadge()}
      </div>

      <div className="kiosk-status-content">
        {renderHero()}

        {/* Compact Policy & Live Mode Telemetry Grid */}
        <div className="kiosk-info-grid">
          <div className="kiosk-info-cell">
            <span>Chế độ quét</span>
            <strong style={{ color: autoScan ? '#34d399' : '#fbbf24' }}>
              {autoScan ? 'Tự động (Auto Scan)' : 'Quét thủ công'}
            </strong>
          </div>
          <div className="kiosk-info-cell">
            <span>Khung Check-in</span>
            <strong>
              {config.checkin_window_start} – {config.checkin_window_end}
            </strong>
          </div>
          <div className="kiosk-info-cell">
            <span>Check-out sớm nhất</span>
            <strong>Từ {config.checkout_earliest_time}</strong>
          </div>
          <div className="kiosk-info-cell">
            <span>Mô hình AI</span>
            <strong>InsightFace {engine.model_name}</strong>
          </div>
        </div>
      </div>

      {/* Control Dock: Auto Scan hides manual button to avoid user confusion */}
      <div className="kiosk-control-dock">
        {autoScan ? (
          <div className="kiosk-autoscan-strip">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
              <Sparkles size={15} />
              <span>Tự động quét đang bật — Chỉ cần nhìn vào camera</span>
            </span>
            <button type="button" className="kiosk-link-btn" onClick={onToggleAutoScan}>
              Thủ công
            </button>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <button
              type="button"
              className="ff-btn primary full"
              disabled={isScanning || cameraStatus !== 'ready' || !engine.ready || !backendOnline}
              onClick={onTriggerManualScan}
            >
              <ScanFace size={18} />
              <span>{isScanning ? 'Đang xác minh danh tính...' : 'Nhận diện & Chấm công'}</span>
            </button>
            <button type="button" className="kiosk-link-btn" onClick={onToggleAutoScan}>
              Bật lại chế độ Tự động quét (Auto Scan)
            </button>
          </div>
        )}

        <p
          style={{
            margin: 0,
            fontSize: 11,
            color: '#7693a6',
            display: 'flex',
            alignItems: 'center',
            gap: 5,
          }}
        >
          {engine.liveness_implemented ? (
            <ShieldCheck size={12} color="#34d399" style={{ flex: 'none' }} />
          ) : (
            <ShieldAlert size={12} color="#fbbf24" style={{ flex: 'none' }} />
          )}
          <span>
            {engine.liveness_implemented
              ? `Liveness đa khung hình (2d106det${engine.pad_model_loaded ? ' + PAD ONNX' : ''}) · Không lưu ảnh gốc`
              : 'InsightFace 2D · Chưa bật Liveness Detection · Không lưu ảnh gốc'}
          </span>
        </p>
      </div>
    </aside>
  );
};

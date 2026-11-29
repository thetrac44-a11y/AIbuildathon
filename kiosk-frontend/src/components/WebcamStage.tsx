import React from 'react';
import { Camera, CameraOff, RefreshCw, Users, Video, VideoOff } from 'lucide-react';
import { CameraDeviceOption, CameraStatus } from '../hooks/useWebcam';
import { KioskPreviewResponse, KioskUiState } from '../types/kiosk';

interface WebcamStageProps {
  videoRef: React.RefObject<HTMLVideoElement>;
  overlayCanvasRef: React.RefObject<HTMLCanvasElement>;
  cameraStatus: CameraStatus;
  cameraMessage: string;
  previewHint: string;
  lastPreview: KioskPreviewResponse | null;
  backendOnline: boolean;
  isScanning: boolean;
  uiState?: KioskUiState;
  devices: CameraDeviceOption[];
  selectedDeviceId: string;
  onSelectCamera: (deviceId: string) => void;
  onStartCamera: () => void;
  onStopCamera: () => void;
}

export const WebcamStage: React.FC<WebcamStageProps> = ({
  videoRef,
  overlayCanvasRef,
  cameraStatus,
  cameraMessage,
  previewHint,
  lastPreview,
  backendOnline,
  isScanning,
  uiState,
  devices,
  selectedDeviceId,
  onSelectCamera,
  onStartCamera,
  onStopCamera,
}) => {
  const isOnline = cameraStatus === 'ready';
  const detectedFaceCount = isOnline ? (lastPreview?.face_count ?? 0) : 0;
  const primaryFace = lastPreview?.faces?.[0];

  const facePillTone =
    !isOnline || detectedFaceCount === 0
      ? ''
      : detectedFaceCount > 1
        ? 'face-err'
        : primaryFace?.quality_ok
          ? 'face-ok'
          : 'face-warn';

  const guidanceTone =
    !backendOnline ||
    detectedFaceCount > 1 ||
    uiState === 'liveness_failed' ||
    uiState === 'liveness_error' ||
    uiState === 'system_error' ||
    uiState === 'camera_insufficient_data' ||
    uiState === 'backend_disconnected'
      ? 'err'
      : uiState === 'collecting_frames' ||
          uiState === 'liveness_verifying' ||
          uiState === 'processing' ||
          uiState === 'attendance_processing'
        ? 'ok'
        : detectedFaceCount === 1 && primaryFace?.quality_ok
          ? 'ok'
          : detectedFaceCount === 1
            ? 'warn'
            : '';

  const guidanceText = !backendOnline || uiState === 'backend_disconnected'
    ? 'Không kết nối được Backend — Tạm dừng nhận diện'
    : uiState === 'collecting_frames'
      ? 'Đang thu thập dữ liệu camera — Vui lòng chớp mắt hoặc chuyển động đầu nhẹ'
      : uiState === 'liveness_verifying'
        ? 'Đang xác minh người thật...'
        : uiState === 'processing'
          ? 'Đang nhận diện nhân viên...'
          : uiState === 'attendance_processing'
            ? 'Đang xử lý chấm công...'
            : uiState === 'liveness_failed'
              ? 'Không vượt qua xác minh Liveness — Vui lòng nhìn trực tiếp vào camera'
              : uiState === 'camera_insufficient_data'
                ? 'Không đủ dữ liệu camera — Vui lòng giữ nguyên trước camera'
                : uiState === 'system_error' || uiState === 'liveness_error'
                  ? 'Lỗi xử lý hệ thống — Vui lòng thử lại sau giây lát'
                  : detectedFaceCount > 1
                    ? 'Phát hiện nhiều khuôn mặt — Chỉ để 1 người đứng trước camera'
                    : previewHint && !previewHint.startsWith('Bản xem trước')
                      ? previewHint
                      : 'Căn chỉnh khuôn mặt vào trung tâm khung hình';

  const placeholderTitle =
    cameraStatus === 'loading'
      ? 'Đang khởi động camera...'
      : cameraStatus === 'permission_denied'
        ? 'Cần cấp quyền truy cập Camera'
        : cameraStatus === 'stopped'
          ? 'Camera đang tắt'
          : 'Camera không hoạt động';

  return (
    <section className="kiosk-camera-panel" aria-label="Khu vực camera nhận diện khuôn mặt">
      <div className="kiosk-camera-stage">
        {/* Live Video Stream (object-fit: contain — NEVER stretches or distorts!) */}
        <video ref={videoRef} autoPlay playsInline muted />

        {/* Real-Time 3-Color Face Tracking Bounding Box Canvas */}
        <canvas ref={overlayCanvasRef} aria-label="Khung nhận diện khuôn mặt" />

        {/* Floating Top HUD: Camera Live + Face Count + Camera Selector + Toggle */}
        <div className="kiosk-camera-hud-top">
          <div className="kiosk-camera-hud-group">
            <span className={`kiosk-hud-pill ${isOnline ? 'live' : ''}`}>
              <span className={`kiosk-dot ${isOnline ? 'online' : 'error'}`} />
              <span>{isOnline ? 'CAMERA LIVE' : 'OFFLINE'}</span>
            </span>

            <span className={`kiosk-hud-pill ${facePillTone}`} aria-live="polite">
              <Users size={13} />
              <span>Phát hiện: {detectedFaceCount} khuôn mặt</span>
            </span>
          </div>

          <div className="kiosk-camera-hud-group">
            {devices.length > 0 && (
              <select
                aria-label="Thiết bị camera"
                className="kiosk-camera-select"
                value={selectedDeviceId}
                onChange={(e) => onSelectCamera(e.target.value)}
              >
                <option value="">Camera mặc định</option>
                {devices.map((cam) => (
                  <option key={cam.deviceId} value={cam.deviceId}>
                    {cam.label}
                  </option>
                ))}
              </select>
            )}

            {isOnline ? (
              <button
                type="button"
                className="kiosk-cam-toggle-btn"
                onClick={onStopCamera}
                aria-label="Tắt camera"
              >
                <VideoOff size={14} />
                <span>Tắt camera</span>
              </button>
            ) : (
              <button
                type="button"
                className="kiosk-cam-toggle-btn start"
                disabled={cameraStatus === 'loading'}
                onClick={onStartCamera}
                aria-label="Bật camera"
              >
                <Video size={14} />
                <span>Bật camera</span>
              </button>
            )}
          </div>
        </div>

        {/* Center Face Alignment Target & Subtle Scan Animation */}
        {isOnline && backendOnline && (
          <div className="kiosk-center-guide" aria-hidden="true">
            <div className={`kiosk-face-frame ${detectedFaceCount > 0 ? 'active' : ''}`}>
              {(isScanning || detectedFaceCount === 0) && <div className="kiosk-scan-beam" />}
            </div>
          </div>
        )}

        {/* Floating Bottom Positioning Guidance */}
        {isOnline && (
          <div className={`kiosk-camera-hud-bottom ${guidanceTone}`}>{guidanceText}</div>
        )}

        {/* Camera Off / Denied / Error State */}
        {!isOnline && (
          <div className="kiosk-camera-placeholder">
            {cameraStatus === 'loading' ? (
              <RefreshCw size={46} color="#34d399" className="animate-spin" />
            ) : cameraStatus === 'stopped' ? (
              <Camera size={46} color="#34d399" />
            ) : (
              <CameraOff size={46} color="#f87171" />
            )}
            <strong>{placeholderTitle}</strong>
            <span>{cameraMessage}</span>
            {cameraStatus !== 'loading' && (
              <button
                type="button"
                onClick={onStartCamera}
                className="ff-btn primary"
                style={{ marginTop: 18 }}
              >
                {cameraStatus === 'stopped' ? 'Bật camera' : 'Thử kết nối lại camera'}
              </button>
            )}
          </div>
        )}
      </div>
    </section>
  );
};

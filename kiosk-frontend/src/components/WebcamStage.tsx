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
  const isStarting = cameraStatus === 'loading';
  const isStopped = cameraStatus === 'stopped';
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

  const isProcessingState =
    isScanning ||
    uiState === 'collecting_frames' ||
    uiState === 'liveness_verifying' ||
    uiState === 'processing' ||
    uiState === 'attendance_processing';

  const guidanceTone =
    !backendOnline || detectedFaceCount > 1 || uiState === 'backend_disconnected'
      ? 'err'
      : isProcessingState
        ? ''
        : detectedFaceCount === 1 && primaryFace?.quality_ok
          ? 'ok'
          : detectedFaceCount === 1
            ? 'warn'
            : '';

  const guidanceText: string | null = !backendOnline || uiState === 'backend_disconnected'
    ? 'Mất kết nối máy chủ — Tạm dừng chấm công'
    : isProcessingState
      ? 'Đang nhận diện khuôn mặt...'
      : detectedFaceCount > 1
        ? 'Phát hiện nhiều khuôn mặt — Vui lòng đứng từng người một'
        : detectedFaceCount === 1 && !primaryFace?.quality_ok
          ? previewHint && !previewHint.startsWith('Bản xem trước')
            ? previewHint
            : 'Vui lòng nhìn thẳng vào camera và đảm bảo đủ ánh sáng'
          : null;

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
      {/* Compact Camera Toolbar above video so it NEVER obscures the user's face */}
      <div className="kiosk-camera-toolbar">
        <div className="kiosk-camera-hud-group">
          <span
            className={`kiosk-hud-pill ${
              isOnline ? 'live' : isStarting ? 'starting' : isStopped ? 'stopped' : ''
            }`}
          >
            <span
              className={`kiosk-dot ${
                isOnline ? 'online' : isStarting ? 'info' : isStopped ? 'muted' : 'error'
              }`}
            />
            <span>
              {isOnline
                ? 'CAMERA LIVE'
                : isStarting
                  ? 'ĐANG KHỞI ĐỘNG'
                  : isStopped
                    ? 'ĐÃ TẮT'
                    : 'OFFLINE'}
            </span>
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
              <VideoOff size={13} />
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
              <Video size={13} />
              <span>Bật camera</span>
            </button>
          )}
        </div>
      </div>

      {/* Unobstructed Live Video + Minimal Thin Face Bounding Box Canvas */}
      <div className="kiosk-camera-stage">
        <video ref={videoRef} autoPlay playsInline muted />
        <canvas ref={overlayCanvasRef} aria-label="Khung nhận diện khuôn mặt" />

        {/* Subtle Bottom Guidance Strip only when actionable */}
        {isOnline && guidanceText && (
          <div className={`kiosk-camera-hud-bottom ${guidanceTone}`}>{guidanceText}</div>
        )}

        {/* Camera Off / Denied / Error State */}
        {!isOnline && (
          <div className="kiosk-camera-placeholder">
            {cameraStatus === 'loading' ? (
              <RefreshCw size={36} color="#94a3b8" className="animate-spin" />
            ) : cameraStatus === 'stopped' ? (
              <Camera size={36} color="#94a3b8" />
            ) : (
              <CameraOff size={36} color="#f87171" />
            )}
            <strong>{placeholderTitle}</strong>
            <span>{cameraMessage}</span>
            {cameraStatus !== 'loading' && (
              <button
                type="button"
                onClick={onStartCamera}
                className="ff-btn primary"
                style={{ marginTop: 14 }}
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

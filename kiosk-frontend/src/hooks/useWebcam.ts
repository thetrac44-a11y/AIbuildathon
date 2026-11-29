import { useCallback, useEffect, useRef, useState } from 'react';
import { KioskPreviewResponse } from '../types/kiosk';

export type CameraStatus =
  | 'stopped'
  | 'loading'
  | 'ready'
  | 'permission_denied'
  | 'no_camera'
  | 'in_use'
  | 'unsupported'
  | 'error';

export interface CameraDeviceOption {
  deviceId: string;
  label: string;
}

// Preserved from FaceFlow (experiments/face_webcam_demo/frontend/app.js)
const MAX_CAPTURE_DIM = 960;
const JPEG_QUALITY = 0.86;
const MAX_PAYLOAD_BYTES = 2 * 1024 * 1024; // 2 MB strict cap
const CAMERA_TIMEOUT_MS = 15000;

export function clearOverlayCanvas(canvas: HTMLCanvasElement | null): void {
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.clearRect(0, 0, canvas.width || 0, canvas.height || 0);
}

/**
 * Smooth 3-color Face Tracking Bounding Box renderer (never obscures face features):
 * - Green (#34d399): Face meets quality requirements (single good face)
 * - Amber (#fbbf24): Needs slight position/lighting adjustment
 * - Red (#f87171): Does not meet requirements (multiple faces or severely poor quality)
 */
export function drawFacesOnOverlay(
  canvas: HTMLCanvasElement | null,
  video: HTMLVideoElement | null,
  result: KioskPreviewResponse
): void {
  if (!canvas || !video) return;
  const bounds = video.getBoundingClientRect();
  const width = Math.max(1, Math.round(bounds.width || video.videoWidth || result.width || 640));
  const height = Math.max(1, Math.round(bounds.height || video.videoHeight || result.height || 480));
  canvas.width = width;
  canvas.height = height;

  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.clearRect(0, 0, width, height);

  if (!result.width || !result.height || !result.faces.length) return;

  const scale = Math.min(width / result.width, height / result.height);
  const offsetX = (width - result.width * scale) / 2;
  const offsetY = (height - result.height * scale) / 2;

  ctx.font = 'bold 13px Inter, Segoe UI, Arial, sans-serif';

  for (const face of result.faces) {
    const [x1, y1, x2, y2] = face.bbox;
    const x = x1 * scale + offsetX;
    const y = y1 * scale + offsetY;
    const boxW = (x2 - x1) * scale;
    const boxH = (y2 - y1) * scale;

    const isMultiple = result.face_count > 1;
    const isSevereFail =
      isMultiple ||
      face.det_score < 0.55 ||
      (face.face_width > 0 && face.face_width < 60) ||
      (face.brightness > 0 && face.brightness < 25);

    let color = '#34d399'; // Green: good quality
    let label = 'Mặt đạt chất lượng';

    if (isSevereFail) {
      color = '#f87171'; // Red: does not meet requirements
      label = isMultiple ? 'Nhiều khuôn mặt' : 'Không đạt yêu cầu';
    } else if (!face.quality_ok) {
      color = '#fbbf24'; // Yellow/Amber: needs adjustment
      label = 'Cần điều chỉnh vị trí / ánh sáng';
    }

    // Subtle crisp outer tracking box (thin so it never obstructs face)
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = color;
    ctx.strokeRect(x, y, boxW, boxH);

    // Highlight corner accents outside the face perimeter
    const cornerLen = Math.max(12, Math.min(24, Math.round(Math.min(boxW, boxH) * 0.16)));
    ctx.lineWidth = 4;
    ctx.beginPath();
    // Top-left
    ctx.moveTo(x, y + cornerLen);
    ctx.lineTo(x, y);
    ctx.lineTo(x + cornerLen, y);
    // Top-right
    ctx.moveTo(x + boxW - cornerLen, y);
    ctx.lineTo(x + boxW, y);
    ctx.lineTo(x + boxW, y + cornerLen);
    // Bottom-left
    ctx.moveTo(x, y + boxH - cornerLen);
    ctx.lineTo(x, y + boxH);
    ctx.lineTo(x + cornerLen, y + boxH);
    // Bottom-right
    ctx.moveTo(x + boxW - cornerLen, y + boxH);
    ctx.lineTo(x + boxW, y + boxH);
    ctx.lineTo(x + boxW, y + boxH - cornerLen);
    ctx.stroke();

    // Floating label positioned cleanly above the face box (never covers face)
    const labelY = Math.max(22, y - 10);
    ctx.fillStyle = color;
    ctx.fillText(label, x, labelY);
  }
}

export function useWebcam(enabled: boolean) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const captureCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const requestIdRef = useRef<number>(0);
  const selectedDeviceIdRef = useRef<string>('');
  const manuallyStoppedRef = useRef<boolean>(false);

  const [cameraStatus, setCameraStatus] = useState<CameraStatus>(enabled ? 'loading' : 'stopped');
  const [cameraMessage, setCameraMessage] = useState<string>(
    enabled ? 'Đang khởi động camera...' : 'Camera đang tắt'
  );
  const [devices, setDevices] = useState<CameraDeviceOption[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>('');

  const stopCameraTracks = useCallback((nextStatus: CameraStatus = 'stopped', msg = 'Camera đang tắt') => {
    requestIdRef.current += 1;
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        try {
          track.onended = null;
          track.stop();
        } catch {
          // ignore stop errors
        }
      }
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    clearOverlayCanvas(overlayCanvasRef.current);
    setCameraStatus(nextStatus);
    setCameraMessage(msg);
  }, []);

  const stopCamera = useCallback(() => {
    manuallyStoppedRef.current = true;
    stopCameraTracks('stopped', 'Camera đang tắt');
  }, [stopCameraTracks]);

  const refreshDevices = useCallback(async () => {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    try {
      const list = await navigator.mediaDevices.enumerateDevices();
      const cams = list
        .filter((d) => d.kind === 'videoinput')
        .map((d, idx) => ({
          deviceId: d.deviceId,
          label: d.label || `Camera ${idx + 1}`,
        }));
      setDevices(cams);
    } catch {
      // Device list is optional; getUserMedia reports camera errors directly.
    }
  }, []);

  const startCamera = useCallback(
    async (overrideDeviceId?: string) => {
      manuallyStoppedRef.current = false;
      stopCameraTracks('loading', 'Đang xin quyền camera...');
      const requestId = requestIdRef.current;

      if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function') {
        setCameraStatus('unsupported');
        setCameraMessage(
          'Trình duyệt không hỗ trợ camera trên trang này. Hãy dùng Chrome/Edge tại localhost/127.0.0.1 hoặc HTTPS.'
        );
        return;
      }

      const targetDevice = overrideDeviceId !== undefined ? overrideDeviceId : selectedDeviceIdRef.current;
      const videoConstraint: MediaTrackConstraints = targetDevice
        ? { deviceId: { exact: targetDevice } }
        : { facingMode: 'user' };

      let timeoutId: number | undefined;
      try {
        // Strictly video only — NEVER request audio / microphone!
        const mediaPromise = navigator.mediaDevices.getUserMedia({
          video: videoConstraint,
          audio: false,
        });

        // Clean up late-arriving stream if another request superseded this one (FaceFlow race guard)
        mediaPromise
          .then((lateStream) => {
            if (requestId !== requestIdRef.current) {
              lateStream.getTracks().forEach((t) => {
                try {
                  t.stop();
                } catch {
                  // ignore
                }
              });
            }
          })
          .catch(() => {});

        const stream = await Promise.race<MediaStream>([
          mediaPromise,
          new Promise<never>((_, reject) => {
            timeoutId = window.setTimeout(() => {
              const err = new Error(
                'Hết thời gian chờ quyền camera. Hãy thử trong Chrome/Edge và cấp quyền camera.'
              );
              err.name = 'TimeoutError';
              reject(err);
            }, CAMERA_TIMEOUT_MS);
          }),
        ]);

        if (requestId !== requestIdRef.current) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }

        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play().catch(() => {});
        }

        const primaryTrack = stream.getVideoTracks()[0];
        if (primaryTrack) {
          primaryTrack.onended = () => {
            if (requestId === requestIdRef.current) {
              stopCameraTracks('error', 'Camera mất kết nối. Hãy bật lại camera.');
            }
          };
          const trackDeviceId = primaryTrack.getSettings?.()?.deviceId;
          if (trackDeviceId && !targetDevice) {
            selectedDeviceIdRef.current = trackDeviceId;
            setSelectedDeviceId(trackDeviceId);
          }
        }

        await refreshDevices();
        if (requestId !== requestIdRef.current) return;
        setCameraStatus('ready');
        setCameraMessage('Camera đang hoạt động');
      } catch (err) {
        if (requestId !== requestIdRef.current) return;
        const name = (err as { name?: string })?.name || '';
        const errMsg = (err as { message?: string })?.message || '';
        if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
          stopCameraTracks(
            'permission_denied',
            'Bạn đã từ chối quyền camera. Hãy cấp quyền trong trình duyệt rồi thử lại.'
          );
        } else if (
          name === 'NotFoundError' ||
          name === 'DevicesNotFoundError' ||
          name === 'OverconstrainedError'
        ) {
          stopCameraTracks(
            'no_camera',
            'Không tìm thấy webcam phù hợp. Hãy kiểm tra thiết bị hoặc chọn camera khác.'
          );
        } else if (name === 'NotReadableError' || name === 'TrackStartError') {
          stopCameraTracks(
            'in_use',
            'Webcam đang được ứng dụng khác sử dụng hoặc mất kết nối.'
          );
        } else {
          stopCameraTracks(
            'error',
            errMsg ? `Không mở được camera: ${errMsg}` : 'Không thể mở camera. Vui lòng thử lại.'
          );
        }
      } finally {
        if (timeoutId !== undefined) {
          window.clearTimeout(timeoutId);
        }
      }
    },
    [refreshDevices, stopCameraTracks]
  );

  useEffect(() => {
    if (!enabled) {
      stopCameraTracks('stopped', 'Camera đang tắt');
      return;
    }
    if (!manuallyStoppedRef.current) {
      void startCamera();
    }

    const handleVisibility = () => {
      if (document.hidden) {
        stopCameraTracks('stopped', 'Camera tạm dừng khi ẩn cửa sổ');
      } else if (enabled && !manuallyStoppedRef.current) {
        void startCamera();
      }
    };
    const handlePageHide = () => stopCameraTracks('stopped', 'Camera đang tắt');

    document.addEventListener('visibilitychange', handleVisibility);
    window.addEventListener('pagehide', handlePageHide);
    return () => {
      document.removeEventListener('visibilitychange', handleVisibility);
      window.removeEventListener('pagehide', handlePageHide);
      stopCameraTracks('stopped', 'Camera đang tắt');
    };
  }, [enabled, startCamera, stopCameraTracks]);

  const selectCamera = useCallback(
    (deviceId: string) => {
      selectedDeviceIdRef.current = deviceId;
      setSelectedDeviceId(deviceId);
      if (enabled && streamRef.current) {
        void startCamera(deviceId);
      }
    },
    [enabled, startCamera]
  );

  const captureFrame = useCallback((): string | null => {
    const video = videoRef.current;
    if (!video || !streamRef.current || cameraStatus !== 'ready') return null;

    const srcWidth = video.videoWidth || 640;
    const srcHeight = video.videoHeight || 480;
    if (srcWidth <= 0 || srcHeight <= 0) return null;

    try {
      // FaceFlow exact resize rule: longest edge <= 960px, JPEG 0.86, capped < 2 MB
      const scale = Math.min(1, MAX_CAPTURE_DIM / Math.max(srcWidth, srcHeight));
      const dstWidth = Math.max(1, Math.round(srcWidth * scale));
      const dstHeight = Math.max(1, Math.round(srcHeight * scale));

      if (!captureCanvasRef.current) {
        captureCanvasRef.current = document.createElement('canvas');
      }
      const canvas = captureCanvasRef.current;
      canvas.width = dstWidth;
      canvas.height = dstHeight;

      const ctx = canvas.getContext('2d');
      if (!ctx) return null;
      ctx.drawImage(video, 0, 0, dstWidth, dstHeight);

      let dataUrl = canvas.toDataURL('image/jpeg', JPEG_QUALITY);
      if (!dataUrl || !dataUrl.startsWith('data:image/') || dataUrl.length < 40) {
        return null;
      }
      const approxBytes = Math.ceil(((dataUrl.length - dataUrl.indexOf(',') - 1) * 3) / 4);
      if (approxBytes > MAX_PAYLOAD_BYTES) {
        dataUrl = canvas.toDataURL('image/jpeg', 0.68);
      }
      return dataUrl && dataUrl.startsWith('data:image/') && dataUrl.length >= 40 ? dataUrl : null;
    } catch {
      return null;
    }
  }, [cameraStatus]);

  return {
    videoRef,
    overlayCanvasRef,
    cameraStatus,
    cameraMessage,
    devices,
    selectedDeviceId,
    selectCamera,
    startCamera: () => startCamera(),
    retryCamera: () => startCamera(),
    stopCamera,
    captureFrame,
  };
}

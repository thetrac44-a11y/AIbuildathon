import { useCallback, useEffect, useRef, useState } from 'react';
import { KioskApiError, previewKioskFrame, scanFaceFrame } from '../services/kioskApi';
import {
  KioskPreviewResponse,
  KioskScanResponse,
  KioskUiState,
  ScanPipelineStage,
} from '../types/kiosk';
import { CameraStatus, clearOverlayCanvas, drawFacesOnOverlay } from './useWebcam';

interface UseFaceScanOptions {
  enabled: boolean;
  cameraStatus: CameraStatus;
  videoRef: React.RefObject<HTMLVideoElement>;
  overlayCanvasRef: React.RefObject<HTMLCanvasElement>;
  captureFrame: () => string | null;
  scanIntervalMs: number;
  autoScan: boolean;
  previewFps: number;
  livenessRequired?: boolean;
  livenessFrameCount?: number;
  livenessCaptureGapMs?: number;
  onSessionLost: () => void;
  onDeviceDisabled: (message: string) => void;
  onPunchRecorded?: () => void;
}

export interface LivenessCaptureProgress {
  captured: number;
  total: number;
}

const SUCCESS_OVERLAY_MS = 4200;
const FEEDBACK_RESET_MS = 3200;
const ERROR_RESET_MS = 4000;
const DEFAULT_LIVENESS_FRAMES = 4;
const DEFAULT_LIVENESS_GAP_MS = 240;
const FRAME_COLLECTION_TIMEOUT_MS = 4500;
const SCAN_WATCHDOG_TIMEOUT_MS = 18000;

function sleepMs(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

export function useFaceScan({
  enabled,
  cameraStatus,
  videoRef,
  overlayCanvasRef,
  captureFrame,
  scanIntervalMs,
  autoScan,
  previewFps,
  livenessRequired = false,
  livenessFrameCount = DEFAULT_LIVENESS_FRAMES,
  livenessCaptureGapMs = DEFAULT_LIVENESS_GAP_MS,
  onSessionLost,
  onDeviceDisabled,
  onPunchRecorded,
}: UseFaceScanOptions) {
  const [pipelineStage, setPipelineStage] = useState<ScanPipelineStage>('idle');
  const [uiState, setUiState] = useState<KioskUiState>('camera_loading');
  const [statusMessage, setStatusMessage] = useState<string>('Vui lòng đứng trước camera');
  const [previewHint, setPreviewHint] = useState<string>(
    `Bản xem trước FaceFlow quét tối đa ${previewFps} frame/giây.`
  );
  const [lastPreview, setLastPreview] = useState<KioskPreviewResponse | null>(null);
  const [lastOutcome, setLastOutcome] = useState<KioskScanResponse | null>(null);
  // Temporary captured photo kept strictly in React RAM (NEVER persisted)
  const [lastSnapshot, setLastSnapshot] = useState<string | null>(null);
  const [showSuccessOverlay, setShowSuccessOverlay] = useState<boolean>(false);
  const [isScanning, setIsScanning] = useState<boolean>(false);
  const [livenessProgress, setLivenessProgress] = useState<LivenessCaptureProgress | null>(null);

  // Strict single-flight mutexes: ZERO parallel /kiosk/scan or /kiosk/preview calls!
  const inFlightRef = useRef<boolean>(false);
  const previewBusyRef = useRef<boolean>(false);
  const lastPreviewRef = useRef<KioskPreviewResponse | null>(null);
  const cooldownUntilRef = useRef<number>(0);
  const consecutiveErrorsRef = useRef<number>(0);
  const mountedRef = useRef<boolean>(true);

  // Timers (all cancelled cleanly on transition, completion, or unmount)
  const resetTimerRef = useRef<number | null>(null);
  const overlayTimerRef = useRef<number | null>(null);
  const autoTriggerTimerRef = useRef<number | null>(null);
  const stageTimersRef = useRef<number[]>([]);
  const watchdogTimerRef = useRef<number | null>(null);

  // Stable refs for mutable props & callbacks so 500ms preview re-renders NEVER reset Auto-Scan timers!
  const enabledRef = useRef<boolean>(enabled);
  const cameraStatusRef = useRef<CameraStatus>(cameraStatus);
  const autoScanRef = useRef<boolean>(autoScan);
  const scanIntervalMsRef = useRef<number>(scanIntervalMs);
  const showSuccessOverlayRef = useRef<boolean>(showSuccessOverlay);
  const livenessRequiredRef = useRef<boolean>(livenessRequired);
  const livenessFrameCountRef = useRef<number>(livenessFrameCount);
  const livenessCaptureGapMsRef = useRef<number>(livenessCaptureGapMs);
  const captureFrameRef = useRef(captureFrame);
  const onSessionLostRef = useRef(onSessionLost);
  const onDeviceDisabledRef = useRef(onDeviceDisabled);
  const onPunchRecordedRef = useRef(onPunchRecorded);

  enabledRef.current = enabled;
  cameraStatusRef.current = cameraStatus;
  autoScanRef.current = autoScan;
  scanIntervalMsRef.current = scanIntervalMs;
  showSuccessOverlayRef.current = showSuccessOverlay;
  livenessRequiredRef.current = livenessRequired;
  livenessFrameCountRef.current = livenessFrameCount;
  livenessCaptureGapMsRef.current = livenessCaptureGapMs;
  captureFrameRef.current = captureFrame;
  onSessionLostRef.current = onSessionLost;
  onDeviceDisabledRef.current = onDeviceDisabled;
  onPunchRecordedRef.current = onPunchRecorded;

  const clearStageTimers = useCallback(() => {
    for (const id of stageTimersRef.current) {
      window.clearTimeout(id);
    }
    stageTimersRef.current = [];
    if (watchdogTimerRef.current !== null) {
      window.clearTimeout(watchdogTimerRef.current);
      watchdogTimerRef.current = null;
    }
  }, []);

  const clearAutoTrigger = useCallback(() => {
    if (autoTriggerTimerRef.current !== null) {
      window.clearTimeout(autoTriggerTimerRef.current);
      autoTriggerTimerRef.current = null;
    }
  }, []);

  const clearTimers = useCallback(() => {
    if (resetTimerRef.current !== null) {
      window.clearTimeout(resetTimerRef.current);
      resetTimerRef.current = null;
    }
    if (overlayTimerRef.current !== null) {
      window.clearTimeout(overlayTimerRef.current);
      overlayTimerRef.current = null;
    }
    clearAutoTrigger();
    clearStageTimers();
  }, [clearAutoTrigger, clearStageTimers]);

  const scheduleResetToIdle = useCallback((delayMs: number, clearOutcome = true) => {
    if (resetTimerRef.current !== null) {
      window.clearTimeout(resetTimerRef.current);
    }
    resetTimerRef.current = window.setTimeout(() => {
      resetTimerRef.current = null;
      if (!mountedRef.current || inFlightRef.current) return;
      if (clearOutcome) {
        setLastOutcome(null);
        setLastSnapshot(null);
      }
      setPipelineStage('idle');
      setUiState('camera_ready');
      setStatusMessage('Sẵn sàng chấm công');
    }, delayMs);
  }, []);

  // Sync camera hardware state into UI state
  useEffect(() => {
    if (!enabled) {
      clearAutoTrigger();
      clearOverlayCanvas(overlayCanvasRef.current);
      return;
    }
    if (cameraStatus === 'permission_denied') {
      clearAutoTrigger();
      setPipelineStage('failed');
      setUiState('camera_permission_required');
      setStatusMessage('Bạn đã từ chối quyền camera. Hãy cấp quyền trong trình duyệt rồi thử lại.');
      clearOverlayCanvas(overlayCanvasRef.current);
    } else if (cameraStatus === 'loading') {
      clearAutoTrigger();
      setPipelineStage('idle');
      setUiState('camera_loading');
      setStatusMessage('Đang khởi động camera...');
    } else if (cameraStatus === 'stopped') {
      clearAutoTrigger();
      setPipelineStage('idle');
      setUiState('camera_permission_required');
      setStatusMessage('Camera đang tắt. Nhấn "Bật camera" để bắt đầu nhận diện.');
      setLastSnapshot(null);
      setLastPreview(null);
      lastPreviewRef.current = null;
      clearOverlayCanvas(overlayCanvasRef.current);
    } else if (cameraStatus === 'ready') {
      setUiState((prev) =>
        prev === 'camera_loading' || prev === 'camera_permission_required' ? 'camera_ready' : prev
      );
      setPipelineStage((prev) => (prev === 'failed' && !inFlightRef.current ? 'idle' : prev));
      setStatusMessage((prev) =>
        prev.includes('camera') || prev.includes('Camera') ? 'Vui lòng đứng trước camera' : prev
      );
      setPreviewHint(`Bản xem trước quét tối đa ${previewFps} frame/giây.`);
    } else {
      clearAutoTrigger();
      setPipelineStage('failed');
      setUiState('camera_permission_required');
      clearOverlayCanvas(overlayCanvasRef.current);
    }
  }, [enabled, cameraStatus, overlayCanvasRef, previewFps, clearAutoTrigger]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimers();
    };
  }, [clearTimers]);

  // Single-flight Anti-Hang State Machine:
  // idle -> face_detected -> collecting_frames -> liveness_checking -> recognizing -> attendance_processing -> success | failed
  const performScan = useCallback(
    async (manual = false) => {
      if (!enabledRef.current || cameraStatusRef.current !== 'ready') return;
      if (inFlightRef.current) return; // Strict single-flight guard
      if (!manual && Date.now() < cooldownUntilRef.current) return;
      // Avoid redundant /kiosk/scan calls on empty rooms when live preview already confirmed 0 faces
      if (!manual && lastPreviewRef.current !== null && lastPreviewRef.current.face_count === 0) {
        return;
      }

      const firstFrame = captureFrameRef.current();
      if (!firstFrame) {
        if (manual) {
          setPipelineStage('failed');
          setUiState('camera_insufficient_data');
          setStatusMessage('Không đủ dữ liệu camera. Vui lòng kiểm tra camera và thử lại.');
          cooldownUntilRef.current = Date.now() + FEEDBACK_RESET_MS;
          scheduleResetToIdle(FEEDBACK_RESET_MS);
        }
        return;
      }

      inFlightRef.current = true;
      setIsScanning(true);
      clearTimers();

      // Temporary burst buffer strictly in JS RAM — ALWAYS cleared in `finally`!
      const burstFrames: string[] = [];
      let scanTimedOutByWatchdog = false;

      // Global hard watchdog guarantees mutex & loading state can NEVER lock forever
      watchdogTimerRef.current = window.setTimeout(() => {
        if (!inFlightRef.current) return;
        scanTimedOutByWatchdog = true;
        inFlightRef.current = false;
        clearStageTimers();
        if (mountedRef.current) {
          setLivenessProgress(null);
          setIsScanning(false);
          setPipelineStage('failed');
          setUiState('backend_disconnected');
          setStatusMessage('Hết thời gian xử lý xác minh. Vui lòng thử lại.');
          cooldownUntilRef.current = Date.now() + ERROR_RESET_MS;
          scheduleResetToIdle(ERROR_RESET_MS);
        }
      }, SCAN_WATCHDOG_TIMEOUT_MS);

      try {
        let primaryFrame = firstFrame;
        let livenessFramesPayload: string[] | undefined;
        const needLiveness = livenessRequiredRef.current;

        if (needLiveness) {
          const targetCount = Math.max(
            3,
            Math.min(6, livenessFrameCountRef.current || DEFAULT_LIVENESS_FRAMES)
          );
          const gapMs = Math.max(50, livenessCaptureGapMsRef.current || DEFAULT_LIVENESS_GAP_MS);
          const collectStartedAt = Date.now();

          burstFrames.push(firstFrame);
          setPipelineStage('collecting_frames');
          setUiState('collecting_frames');
          setStatusMessage('Đang thu thập dữ liệu camera. Vui lòng chớp mắt hoặc chuyển động đầu nhẹ.');
          setLivenessProgress({ captured: 1, total: targetCount });

          for (let i = 1; i < targetCount; i += 1) {
            await sleepMs(gapMs);
            if (!mountedRef.current || scanTimedOutByWatchdog) {
              return;
            }
            if (Date.now() - collectStartedAt > FRAME_COLLECTION_TIMEOUT_MS) {
              setLivenessProgress(null);
              setPipelineStage('failed');
              setUiState('camera_insufficient_data');
              setStatusMessage('Không đủ dữ liệu camera (quá thời gian thu khung hình). Vui lòng thử lại.');
              cooldownUntilRef.current = Date.now() + FEEDBACK_RESET_MS;
              scheduleResetToIdle(FEEDBACK_RESET_MS);
              return;
            }
            if (cameraStatusRef.current !== 'ready') {
              setLivenessProgress(null);
              setPipelineStage('failed');
              setUiState('camera_permission_required');
              setStatusMessage('Camera bị gián đoạn trong lúc thu thập dữ liệu. Vui lòng bật lại camera.');
              return;
            }
            const nextFrame = captureFrameRef.current();
            if (!nextFrame) {
              setLivenessProgress(null);
              setPipelineStage('failed');
              setUiState('camera_insufficient_data');
              setStatusMessage('Không đủ dữ liệu camera. Vui lòng giữ camera ổn định và thử lại.');
              cooldownUntilRef.current = Date.now() + FEEDBACK_RESET_MS;
              scheduleResetToIdle(FEEDBACK_RESET_MS);
              return;
            }
            burstFrames.push(nextFrame);
            setLivenessProgress({ captured: burstFrames.length, total: targetCount });
          }

          primaryFrame = burstFrames[burstFrames.length - 1];
          livenessFramesPayload = [...burstFrames];
          setLivenessProgress(null);
        }

        if (!mountedRef.current || scanTimedOutByWatchdog) return;

        // Transition through active server-verification stages while awaiting POST /api/kiosk/scan
        if (needLiveness) {
          setPipelineStage('liveness_checking');
          setUiState('liveness_verifying');
          setStatusMessage('Đang xác minh người thật...');

          stageTimersRef.current.push(
            window.setTimeout(() => {
              if (!mountedRef.current || !inFlightRef.current) return;
              setPipelineStage('recognizing');
              setUiState('processing');
              setStatusMessage('Đang nhận diện nhân viên...');
            }, 550)
          );
          stageTimersRef.current.push(
            window.setTimeout(() => {
              if (!mountedRef.current || !inFlightRef.current) return;
              setPipelineStage('attendance_processing');
              setUiState('attendance_processing');
              setStatusMessage('Đang xử lý chấm công...');
            }, 1150)
          );
        } else {
          setPipelineStage('recognizing');
          setUiState('processing');
          setStatusMessage('Đang nhận diện nhân viên...');

          stageTimersRef.current.push(
            window.setTimeout(() => {
              if (!mountedRef.current || !inFlightRef.current) return;
              setPipelineStage('attendance_processing');
              setUiState('attendance_processing');
              setStatusMessage('Đang xử lý chấm công...');
            }, 650)
          );
        }

        const res = await scanFaceFrame(primaryFrame, livenessFramesPayload);
        clearStageTimers();
        if (!mountedRef.current || scanTimedOutByWatchdog) return;

        consecutiveErrorsRef.current = 0;
        setLastOutcome(res);

        if (
          res.employee &&
          res.status !== 'liveness_failed' &&
          res.status !== 'liveness_error' &&
          res.status !== 'system_error'
        ) {
          // Keep temporary capture in RAM for Identity Card only when matched
          setLastSnapshot(primaryFrame);
        } else {
          setLastSnapshot(null);
        }

        // Strict confirmation check: NEVER display success unless Backend explicitly confirmed Attendance write!
        const isConfirmedSuccess =
          res.status === 'recognition_success' &&
          res.recognized === true &&
          res.result === 'success' &&
          (res.action === 'check_in' || res.action === 'check_out') &&
          Boolean(res.employee);

        if (isConfirmedSuccess) {
          setPipelineStage('success');
          setUiState('recognition_success');
          setStatusMessage(res.message || 'Chấm công thành công.');
          setShowSuccessOverlay(true);
          onPunchRecordedRef.current?.();
          cooldownUntilRef.current = Date.now() + SUCCESS_OVERLAY_MS;
          overlayTimerRef.current = window.setTimeout(() => {
            overlayTimerRef.current = null;
            if (!mountedRef.current) return;
            setShowSuccessOverlay(false);
            setLastOutcome(null);
            setLastSnapshot(null);
            setPipelineStage('idle');
            setUiState('camera_ready');
            setStatusMessage('Sẵn sàng chấm công');
          }, SUCCESS_OVERLAY_MS);
        } else if (res.status === 'liveness_failed') {
          setPipelineStage('failed');
          setUiState('liveness_failed');
          setStatusMessage(
            res.message ||
              'Không vượt qua xác minh Liveness. Vui lòng nhìn trực tiếp vào camera và thử lại.'
          );
          onPunchRecordedRef.current?.();
          cooldownUntilRef.current = Date.now() + 3400;
          scheduleResetToIdle(3400);
        } else if (res.status === 'liveness_error' || res.status === 'system_error') {
          setPipelineStage('failed');
          setUiState(res.status);
          setStatusMessage(
            res.message || 'Lỗi xử lý hệ thống. Vui lòng thử lại hoặc liên hệ quản trị viên.'
          );
          onPunchRecordedRef.current?.();
          cooldownUntilRef.current = Date.now() + ERROR_RESET_MS;
          scheduleResetToIdle(ERROR_RESET_MS);
        } else if (res.status === 'multiple_faces') {
          setPipelineStage('failed');
          setUiState('multiple_faces');
          setStatusMessage(res.message || 'Có nhiều khuôn mặt trong khung hình');
          cooldownUntilRef.current = Date.now() + FEEDBACK_RESET_MS;
          scheduleResetToIdle(FEEDBACK_RESET_MS);
        } else if (res.status === 'face_not_found') {
          setPipelineStage('idle');
          setUiState('face_not_found');
          setStatusMessage(manual ? res.message || 'Không thấy khuôn mặt rõ ràng.' : 'Sẵn sàng chấm công');
          cooldownUntilRef.current = Date.now() + 1200;
        } else if (res.status === 'attendance_already_completed') {
          setPipelineStage('success');
          setUiState('attendance_already_completed');
          setStatusMessage(res.message);
          onPunchRecordedRef.current?.();
          cooldownUntilRef.current = Date.now() + 3800;
          scheduleResetToIdle(3800);
        } else if (res.status === 'attendance_blocked' || res.status === 'engine_unavailable') {
          setPipelineStage('failed');
          setUiState('attendance_blocked');
          setStatusMessage(res.message);
          onPunchRecordedRef.current?.();
          cooldownUntilRef.current = Date.now() + 3800;
          scheduleResetToIdle(3800);
        } else if (res.status === 'device_disabled') {
          setPipelineStage('failed');
          setUiState('device_disabled');
          setStatusMessage(res.message);
          onDeviceDisabledRef.current(res.message);
        } else {
          setPipelineStage('failed');
          setUiState('recognition_failed');
          setStatusMessage(res.message || 'Không tìm thấy nhân viên phù hợp trong hệ thống.');
          onPunchRecordedRef.current?.();
          cooldownUntilRef.current = Date.now() + 2600;
          scheduleResetToIdle(FEEDBACK_RESET_MS);
        }
      } catch (err) {
        clearStageTimers();
        if (!mountedRef.current || scanTimedOutByWatchdog) return;
        setPipelineStage('failed');
        setLastSnapshot(null);

        if (err instanceof KioskApiError) {
          if (err.status === 401) {
            onSessionLostRef.current();
            return;
          }
          if (err.status === 403) {
            setUiState('device_disabled');
            setStatusMessage(err.message);
            onDeviceDisabledRef.current(err.message);
            return;
          }
          if (err.isNetworkError || err.status === 0) {
            consecutiveErrorsRef.current += 1;
            const backoff = Math.min(8000, 3000 * consecutiveErrorsRef.current);
            setUiState('backend_disconnected');
            setStatusMessage(err.message || 'Không kết nối được Backend. Đang tự động thử lại...');
            cooldownUntilRef.current = Date.now() + backoff;
            scheduleResetToIdle(backoff);
            return;
          }
          if (err.status >= 500) {
            consecutiveErrorsRef.current += 1;
            setUiState('system_error');
            setStatusMessage(
              `Lỗi xử lý hệ thống (${err.status}). Vui lòng thử lại hoặc liên hệ quản trị viên.`
            );
            cooldownUntilRef.current = Date.now() + ERROR_RESET_MS;
            scheduleResetToIdle(ERROR_RESET_MS);
            return;
          }
          setUiState('recognition_failed');
          setStatusMessage(err.message || 'Không tìm thấy nhân viên.');
          cooldownUntilRef.current = Date.now() + FEEDBACK_RESET_MS;
          scheduleResetToIdle(FEEDBACK_RESET_MS);
        } else {
          setUiState('system_error');
          setStatusMessage('Lỗi xử lý hệ thống không xác định. Vui lòng thử lại.');
          cooldownUntilRef.current = Date.now() + ERROR_RESET_MS;
          scheduleResetToIdle(ERROR_RESET_MS);
        }
      } finally {
        clearStageTimers();
        burstFrames.length = 0;
        inFlightRef.current = false;
        if (mountedRef.current) {
          setLivenessProgress(null);
          setIsScanning(false);
        }
      }
    },
    [clearTimers, clearStageTimers, scheduleResetToIdle]
  );

  // FaceFlow real-time bounding-box preview loop (1–3 fps via POST /api/kiosk/preview)
  // Uses stable refs so re-renders NEVER cancel/restart the Auto-Scan interval!
  const runPreviewOnce = useCallback(async () => {
    if (
      !enabledRef.current ||
      cameraStatusRef.current !== 'ready' ||
      previewBusyRef.current ||
      inFlightRef.current ||
      showSuccessOverlayRef.current
    ) {
      return;
    }
    const frame = captureFrameRef.current();
    if (!frame) return;

    previewBusyRef.current = true;
    try {
      const res = await previewKioskFrame(frame);
      if (!mountedRef.current) return;

      lastPreviewRef.current = res;
      setLastPreview(res);
      drawFacesOnOverlay(overlayCanvasRef.current, videoRef.current, res);
      setPreviewHint(res.guidance);

      if (!inFlightRef.current) {
        setUiState((prev) => {
          if (prev === 'camera_ready' || prev === 'face_not_found' || prev === 'face_detected') {
            if (res.face_count === 1 && res.ready_to_capture) {
              setPipelineStage('face_detected');
              return 'face_detected';
            }
            if (res.face_count > 1) {
              setPipelineStage('failed');
              return 'multiple_faces';
            }
            setPipelineStage('idle');
            return 'camera_ready';
          }
          return prev;
        });

        // Direct State-Machine handoff: when 1 quality face is detected in Auto-Scan mode,
        // transition promptly from `face_detected` -> `collecting_frames` without hanging!
        if (
          res.face_count === 1 &&
          res.ready_to_capture &&
          autoScanRef.current &&
          enabledRef.current &&
          !inFlightRef.current &&
          Date.now() >= cooldownUntilRef.current &&
          autoTriggerTimerRef.current === null
        ) {
          const effectiveInterval = Math.max(800, scanIntervalMsRef.current || 1800);
          // Fast 350ms handoff for normal Kiosk intervals (<= 10s); preserves long test intervals cleanly
          const handoffDelayMs =
            effectiveInterval <= 10000 ? Math.min(350, effectiveInterval) : Math.round(effectiveInterval * 0.25);
          autoTriggerTimerRef.current = window.setTimeout(() => {
            autoTriggerTimerRef.current = null;
            if (
              mountedRef.current &&
              enabledRef.current &&
              autoScanRef.current &&
              cameraStatusRef.current === 'ready' &&
              !inFlightRef.current &&
              Date.now() >= cooldownUntilRef.current
            ) {
              void performScan(false);
            }
          }, handoffDelayMs);
        } else if (res.face_count !== 1 || !res.ready_to_capture) {
          clearAutoTrigger();
        }
      }
    } catch (err) {
      if (!mountedRef.current) return;
      if (err instanceof KioskApiError) {
        if (err.status === 401) {
          onSessionLostRef.current();
        } else if (err.status === 403) {
          onDeviceDisabledRef.current(err.message);
        } else if (!err.isNetworkError) {
          setPreviewHint(err.message);
        }
      }
    } finally {
      previewBusyRef.current = false;
    }
  }, [overlayCanvasRef, videoRef, performScan, clearAutoTrigger]);

  // Stable preview interval (never restarted by preview state updates!)
  useEffect(() => {
    if (!enabled || cameraStatus !== 'ready') return;
    const clampedFps = Math.max(1, Math.min(3, previewFps || 2));
    const intervalMs = Math.round(1000 / clampedFps);
    const id = window.setInterval(() => {
      void runPreviewOnce();
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [enabled, cameraStatus, previewFps, runPreviewOnce]);

  // Stable Auto-Scan periodic backup timer (NEVER reset by 500ms preview re-renders!)
  useEffect(() => {
    if (!enabled || !autoScan || cameraStatus !== 'ready') {
      clearAutoTrigger();
      return;
    }
    const interval = Math.max(800, scanIntervalMs);
    const id = window.setInterval(() => {
      void performScan(false);
    }, interval);
    return () => {
      window.clearInterval(id);
      clearAutoTrigger();
    };
  }, [enabled, autoScan, cameraStatus, scanIntervalMs, performScan, clearAutoTrigger]);

  const dismissOverlay = useCallback(() => {
    clearTimers();
    setShowSuccessOverlay(false);
    setLastOutcome(null);
    setLastSnapshot(null);
    setPipelineStage('idle');
    setUiState('camera_ready');
    setStatusMessage('Sẵn sàng chấm công');
  }, [clearTimers]);

  const clearIdentity = useCallback(() => {
    clearTimers();
    setShowSuccessOverlay(false);
    setLastOutcome(null);
    setLastSnapshot(null);
    setPipelineStage('idle');
    setUiState('camera_ready');
    setStatusMessage('Vui lòng đứng trước camera');
  }, [clearTimers]);

  return {
    pipelineStage,
    uiState,
    statusMessage,
    previewHint,
    lastPreview,
    lastOutcome,
    lastSnapshot,
    showSuccessOverlay,
    isScanning,
    livenessProgress,
    triggerManualScan: () => performScan(true),
    dismissOverlay,
    clearIdentity,
  };
}

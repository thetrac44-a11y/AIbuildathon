import React, { useCallback, useEffect, useState } from 'react';
import { AttendanceStatusPanel } from '../components/AttendanceStatusPanel';
import { KioskDrawer, KioskDrawerMode } from '../components/KioskDrawer';
import { KioskFooter } from '../components/KioskFooter';
import { KioskHeader } from '../components/KioskHeader';
import { RecognitionOverlay } from '../components/RecognitionOverlay';
import { WebcamStage } from '../components/WebcamStage';
import { useFaceScan } from '../hooks/useFaceScan';
import { useWebcam } from '../hooks/useWebcam';
import {
  getKioskRecent,
  getKioskStatus,
  KioskApiError,
} from '../services/kioskApi';
import {
  FaceEngineInfo,
  KioskDeviceInfo,
  KioskRecentSummaryResponse,
  KioskRuntimeConfig,
} from '../types/kiosk';

interface KioskPageProps {
  device: KioskDeviceInfo;
  engine: FaceEngineInfo;
  config: KioskRuntimeConfig;
  onSessionLost: (notice?: string, isRevoked?: boolean) => void;
  onConfigUpdated: (
    device: KioskDeviceInfo,
    engine: FaceEngineInfo,
    config: KioskRuntimeConfig
  ) => void;
}

const ENV_SCAN_INTERVAL = Number(import.meta.env?.VITE_SCAN_INTERVAL_MS || 0);

export const KioskPage: React.FC<KioskPageProps> = ({
  device,
  engine,
  config,
  onSessionLost,
  onConfigUpdated,
}) => {
  const [drawerMode, setDrawerMode] = useState<KioskDrawerMode>(null);
  const [autoScan, setAutoScan] = useState<boolean>(config.auto_punch_enabled ?? true);
  const [previewFps, setPreviewFps] = useState<number>(2);
  const [backendOnline, setBackendOnline] = useState<boolean>(true);
  const [recentSummary, setRecentSummary] = useState<KioskRecentSummaryResponse | null>(null);
  const [recentLoading, setRecentLoading] = useState<boolean>(false);
  const [recentError, setRecentError] = useState<string | null>(null);

  const loadRecent = useCallback(async () => {
    setRecentLoading(true);
    setRecentError(null);
    try {
      const data = await getKioskRecent(20);
      setRecentSummary(data);
    } catch (err) {
      if (err instanceof KioskApiError) {
        if (err.status === 401) {
          onSessionLost(
            'Phiên thiết bị đã bị thu hồi hoặc hết hạn. Vui lòng liên hệ HR / Quản trị viên.',
            true
          );
          return;
        }
        if (err.status === 403) {
          onSessionLost(err.message, true);
          return;
        }
        setRecentError(err.message);
      } else {
        setRecentError('Không tải được dữ liệu chấm công hôm nay.');
      }
    } finally {
      setRecentLoading(false);
    }
  }, [onSessionLost]);

  // Keep live webcam active continuously (pause inference while slide-over drawer overlays)
  const {
    videoRef,
    overlayCanvasRef,
    cameraStatus,
    cameraMessage,
    devices,
    selectedDeviceId,
    selectCamera,
    startCamera,
    stopCamera,
    captureFrame,
  } = useWebcam(true);

  const effectiveInterval =
    ENV_SCAN_INTERVAL >= 800 ? ENV_SCAN_INTERVAL : config.scan_interval_ms || 1800;

  const handleRevokedOrLost = useCallback(
    (msg?: string, isRevoked = true) => {
      stopCamera();
      onSessionLost(
        msg || 'Thiết bị đã bị thu hồi quyền hoạt động từ HR Portal. Vui lòng liên hệ HR / Quản trị viên.',
        isRevoked
      );
    },
    [onSessionLost, stopCamera]
  );

  const handleSessionLostCallback = useCallback(() => {
    handleRevokedOrLost(undefined, true);
  }, [handleRevokedOrLost]);

  const handleDeviceDisabledCallback = useCallback(
    (msg: string) => {
      handleRevokedOrLost(msg, true);
    },
    [handleRevokedOrLost]
  );

  const handlePunchRecordedCallback = useCallback(() => {
    void loadRecent();
  }, [loadRecent]);

  const {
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
    triggerManualScan,
    dismissOverlay,
  } = useFaceScan({
    // Strictly disable scan/preview when Backend is offline or drawer is open — NEVER record fake attendance!
    enabled: engine.ready && backendOnline && drawerMode === null,
    cameraStatus,
    videoRef,
    overlayCanvasRef,
    captureFrame,
    scanIntervalMs: effectiveInterval,
    autoScan,
    previewFps,
    livenessRequired: Boolean(config.liveness_required),
    livenessFrameCount: Math.min(config.liveness_max_frames || 6, Math.max(4, config.liveness_min_frames || 3)),
    onSessionLost: handleSessionLostCallback,
    onDeviceDisabled: handleDeviceDisabledCallback,
    onPunchRecorded: handlePunchRecordedCallback,
  });

  useEffect(() => {
    if (drawerMode === 'today') {
      void loadRecent();
    }
  }, [drawerMode, loadRecent]);

  const checkBackendNow = useCallback(async () => {
    try {
      const st = await getKioskStatus();
      setBackendOnline(true);
      onConfigUpdated(st.device, st.engine, st.kiosk_config);
    } catch (err) {
      if (err instanceof KioskApiError) {
        if (err.status === 401) {
          handleRevokedOrLost(
            'Phiên thiết bị đã bị thu hồi hoặc hết hạn. Vui lòng liên hệ HR / Quản trị viên.',
            true
          );
        } else if (err.status === 403) {
          handleRevokedOrLost(err.message, true);
        } else if (err.isNetworkError || err.status >= 500 || err.status === 0) {
          setBackendOnline(false);
        }
      }
    }
  }, [onConfigUpdated, handleRevokedOrLost]);

  // Periodic heartbeat (every 20s online / 10s offline) to enforce remote revocation & auto-reconnect
  useEffect(() => {
    const intervalMs = backendOnline ? 20000 : 10000;
    const id = window.setInterval(() => {
      void checkBackendNow();
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [backendOnline, checkBackendNow]);

  const effectiveUiState = !backendOnline
    ? 'backend_disconnected'
    : !engine.ready
      ? 'attendance_blocked'
      : uiState;

  const effectiveMessage = !backendOnline
    ? 'Mất kết nối tới máy chủ HR Backend. Không ghi nhận chấm công ngoại tuyến.'
    : !engine.ready
      ? engine.error || 'Mô hình InsightFace chưa sẵn sàng trên máy chủ.'
      : statusMessage;

  return (
    <div className="kiosk-shell">
      {/* 1. Slim Dark Navy Enterprise Header (54px) */}
      <KioskHeader
        device={device}
        engineReady={engine.ready}
        backendOnline={backendOnline}
        onOpenToday={() => setDrawerMode('today')}
        onOpenSettings={() => setDrawerMode('settings')}
      />

      {/* 2. Main 2-Zone Smart Kiosk Workspace: Camera (~63%) + Attendance Status (~37%) */}
      <main className="kiosk-main">
        <WebcamStage
          videoRef={videoRef}
          overlayCanvasRef={overlayCanvasRef}
          cameraStatus={cameraStatus}
          cameraMessage={cameraMessage}
          previewHint={previewHint}
          lastPreview={lastPreview}
          backendOnline={backendOnline}
          isScanning={isScanning}
          uiState={effectiveUiState}
          devices={devices}
          selectedDeviceId={selectedDeviceId}
          onSelectCamera={selectCamera}
          onStartCamera={startCamera}
          onStopCamera={stopCamera}
        />

        <AttendanceStatusPanel
          pipelineStage={pipelineStage}
          uiState={effectiveUiState}
          statusMessage={effectiveMessage}
          cameraStatus={cameraStatus}
          lastPreview={lastPreview}
          lastOutcome={lastOutcome}
          lastSnapshot={lastSnapshot}
          isScanning={isScanning}
          livenessProgress={livenessProgress}
          autoScan={autoScan}
          backendOnline={backendOnline}
          engine={engine}
          config={config}
          onToggleAutoScan={() => setAutoScan((v) => !v)}
          onTriggerManualScan={() => void triggerManualScan()}
          onRetryConnection={() => void checkBackendNow()}
        />
      </main>

      {/* 3. Ultra-Slim Bottom Status Bar (32px) */}
      <KioskFooter device={device} backendOnline={backendOnline} appVersion="v2.1.0" />

      {/* Slide-Over Drawer for Today Attendance Summary & Device Settings */}
      <KioskDrawer
        mode={drawerMode}
        device={device}
        engine={engine}
        config={config}
        autoScan={autoScan}
        previewFps={previewFps}
        recentSummary={recentSummary}
        recentLoading={recentLoading}
        recentError={recentError}
        onChangeFps={setPreviewFps}
        onRefreshRecent={() => void loadRecent()}
        onClose={() => setDrawerMode(null)}
      />

      {/* High-Contrast Confirmed Check-In (Emerald) / Check-Out (Blue) Overlay */}
      <RecognitionOverlay
        visible={showSuccessOverlay}
        outcome={lastOutcome}
        snapshot={lastSnapshot}
        onDismiss={dismissOverlay}
      />
    </div>
  );
};

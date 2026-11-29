import React from 'react';
import { KioskUiState } from '../types/kiosk';

interface StatusBannerProps {
  uiState: KioskUiState;
  message: string;
}

const BADGE_LABEL: Record<KioskUiState, string> = {
  device_not_activated: 'Chưa kích hoạt',
  device_activating: 'Đang kích hoạt',
  camera_permission_required: 'Cần camera',
  camera_loading: 'Đang tải camera',
  camera_ready: 'Sẵn sàng',
  face_detected: 'Đã thấy khuôn mặt',
  collecting_frames: 'Đang thu dữ liệu camera',
  liveness_verifying: 'Đang xác minh người thật',
  processing: 'Đang nhận diện nhân viên',
  attendance_processing: 'Đang xử lý chấm công',
  recognition_success: 'Chấm công thành công',
  recognition_failed: 'Không tìm thấy nhân viên',
  liveness_failed: 'Không vượt qua Liveness',
  liveness_error: 'Lỗi xử lý hệ thống',
  camera_insufficient_data: 'Không đủ dữ liệu camera',
  system_error: 'Lỗi xử lý hệ thống',
  multiple_faces: 'Nhiều khuôn mặt',
  face_not_found: 'Chưa thấy mặt',
  backend_disconnected: 'Mất kết nối',
  device_disabled: 'Thiết bị vô hiệu',
  attendance_blocked: 'Bị chặn chấm công',
  attendance_already_completed: 'Đã ghi nhận trước đó',
};

export const StatusBanner: React.FC<StatusBannerProps> = ({ uiState, message }) => {
  const toneClass =
    uiState === 'recognition_success' || uiState === 'face_detected'
      ? 'success'
      : uiState === 'recognition_failed' ||
          uiState === 'liveness_failed' ||
          uiState === 'liveness_error' ||
          uiState === 'camera_insufficient_data' ||
          uiState === 'system_error' ||
          uiState === 'multiple_faces' ||
          uiState === 'backend_disconnected' ||
          uiState === 'device_disabled' ||
          uiState === 'attendance_blocked' ||
          uiState === 'camera_permission_required'
        ? 'error'
        : '';

  return (
    <div className={`ff-message ${toneClass}`} role="status" aria-live="polite">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
        <span>{message}</span>
        <span
          className={`ff-badge ${
            toneClass === 'success' ? '' : toneClass === 'error' ? 'warn' : 'muted'
          }`}
        >
          {BADGE_LABEL[uiState]}
        </span>
      </div>
    </div>
  );
};

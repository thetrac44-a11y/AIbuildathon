export type ScanPipelineStage =
  | 'idle'
  | 'face_detected'
  | 'collecting_frames'
  | 'liveness_checking'
  | 'recognizing'
  | 'attendance_processing'
  | 'success'
  | 'failed';

export type KioskUiState =
  | 'device_not_activated'
  | 'device_activating'
  | 'camera_permission_required'
  | 'camera_loading'
  | 'camera_ready'
  | 'face_detected'
  | 'collecting_frames'
  | 'liveness_verifying'
  | 'processing'
  | 'attendance_processing'
  | 'recognition_success'
  | 'recognition_failed'
  | 'liveness_failed'
  | 'liveness_error'
  | 'camera_insufficient_data'
  | 'system_error'
  | 'multiple_faces'
  | 'face_not_found'
  | 'backend_disconnected'
  | 'device_disabled'
  | 'attendance_blocked'
  | 'attendance_already_completed';

export interface KioskDeviceInfo {
  kiosk_device_id: string;
  device_name: string;
  location_name: string | null;
  branch_name: string | null;
  device_status: string;
  is_active: boolean;
  session_id: string;
  activated_at: string | null;
  last_seen_at: string | null;
}

export interface FaceEngineInfo {
  ready: boolean;
  initialized: boolean;
  provider: string;
  onnx_provider: string;
  model_name: string;
  model_version: string;
  model_checksum: string | null;
  embedding_dimension: number;
  landmarks_ready?: boolean;
  liveness_implemented: boolean;
  pad_model_loaded?: boolean;
  liveness_note: string;
  liveness_error?: string | null;
  error: string | null;
}

export interface KioskRuntimeConfig {
  scan_interval_ms: number;
  employee_cooldown_seconds: number;
  auto_punch_enabled: boolean;
  checkin_window_start: string;
  checkin_window_end: string;
  checkout_earliest_time: string;
  similarity_threshold?: number;
  second_best_margin?: number;
  liveness_required?: boolean;
  liveness_min_frames?: number;
  liveness_max_frames?: number;
}

export interface KioskStatusResponse {
  activated: boolean;
  device: KioskDeviceInfo;
  engine: FaceEngineInfo;
  kiosk_config: KioskRuntimeConfig;
}

export interface KioskActivateResponse {
  status: string;
  device: KioskDeviceInfo;
  engine: FaceEngineInfo;
  kiosk_config: KioskRuntimeConfig;
}

export interface FacePreviewBox {
  bbox: [number, number, number, number];
  det_score: number;
  quality_ok: boolean;
  quality_message: string;
  brightness: number;
  face_width: number;
  face_height: number;
}

export interface KioskPreviewResponse {
  face_count: number;
  ready_to_capture: boolean;
  guidance: string;
  faces: FacePreviewBox[];
  width: number;
  height: number;
}

export interface KioskRecentLogRow {
  id: number;
  employee_id: string | null;
  full_name: string | null;
  department_name: string | null;
  action: string;
  result: string;
  similarity_score: number | null;
  liveness_status?: string | null;
  liveness_score?: number | null;
  failure_code?: string | null;
  message: string | null;
  created_at: string;
  work_date: string | null;
  check_in: string | null;
  check_out: string | null;
  source: string | null;
}

export interface KioskRecentSummaryResponse {
  today: string;
  timezone: string;
  kiosk_device_id: string;
  device_name: string;
  check_ins: number;
  check_outs: number;
  failed_scans: number;
  recent: KioskRecentLogRow[];
}

export interface KioskMatchedEmployee {
  employee_id: string;
  full_name: string;
  department_id: string;
  department_name: string;
  position: string;
  avatar_url?: string | null;
}

export interface KioskAttendanceRecord {
  id: number;
  work_date: string;
  check_in: string | null;
  check_out: string | null;
  status: string;
  source: string;
  work_classification?: string | null;
  review_status?: string | null;
}

export interface KioskAttendanceWarning {
  anomaly_id?: number | null;
  rule_code: string;
  anomaly_type?: string | null;
  severity: 'low' | 'medium' | 'high' | string;
  title: string;
  message: string;
  review_status?: string | null;
  needs_hr_review?: boolean;
  source?: string | null;
}

export interface KioskScanResponse {
  status:
    | 'recognition_success'
    | 'recognition_failed'
    | 'liveness_failed'
    | 'liveness_error'
    | 'system_error'
    | 'multiple_faces'
    | 'face_not_found'
    | 'attendance_blocked'
    | 'attendance_already_completed'
    | 'device_disabled'
    | 'engine_unavailable';
  recognized: boolean;
  action: 'check_in' | 'check_out' | 'none';
  result: string;
  failure_code: string | null;
  message: string;
  employee: KioskMatchedEmployee | null;
  attendance: KioskAttendanceRecord | null;
  similarity_score: number | null;
  liveness: {
    implemented: boolean;
    status: string;
    score?: number | null;
    failure_code?: string | null;
    pad_model_loaded?: boolean;
    note: string;
  };
  cooldown_seconds: number;
  server_time: string;
  timezone?: string;
  review_status?: 'none' | 'pending_review' | string;
  needs_hr_review?: boolean;
  work_classification?: string | null;
  warnings?: KioskAttendanceWarning[];
  warning_rule_codes?: string[];
  has_warnings?: boolean;
  warning_evaluation_status?: 'ok' | 'failed' | 'skipped' | string;
  idempotent_replay?: boolean;
  request_id?: string | null;
}

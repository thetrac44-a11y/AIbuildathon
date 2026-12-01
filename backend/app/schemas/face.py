from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class FacePreviewRequest(BaseModel):
    image: str = Field(..., min_length=32, max_length=3_200_000)


class FaceEnrollRequest(BaseModel):
    frames: List[str] = Field(..., min_length=3, max_length=6)
    consent_given: bool = Field(..., description="Bắt buộc xác nhận đồng ý thu thập dữ liệu khuôn mặt.")
    consent_purpose: str = Field(
        default="Chấm công nhận diện khuôn mặt tại thiết bị Kiosk nội bộ công ty",
        min_length=5,
        max_length=500,
    )
    consent_version: str = Field(default="v1.0", min_length=1, max_length=32)
    notice_snapshot: str = Field(
        default=(
            "Dữ liệu vector khuôn mặt được mã hóa và chỉ phục vụ chấm công nội bộ. "
            "Không lưu ảnh webcam gốc; nhân viên có quyền yêu cầu vô hiệu hóa hoặc xóa hồ sơ bất cứ lúc nào."
        ),
        min_length=10,
        max_length=2000,
    )
    evidence_reference: Optional[str] = Field(default=None, max_length=255)
    re_enroll: bool = Field(default=False)


class FaceProfileStatusUpdateRequest(BaseModel):
    is_active: bool
    reason: Optional[str] = Field(default=None, max_length=500)


class FaceProfileDeleteRequest(BaseModel):
    reason: str = Field(
        default="Nhân viên yêu cầu rút lại đồng ý / xóa hồ sơ khuôn mặt theo chính sách bảo mật",
        min_length=3,
        max_length=500,
    )


class KioskActivateRequest(BaseModel):
    kiosk_device_id: str = Field(..., min_length=3, max_length=64)
    pairing_code: str = Field(..., min_length=6, max_length=64)


class KioskScanRequest(BaseModel):
    image: str = Field(..., min_length=32, max_length=3_200_000)
    liveness_frames: Optional[List[str]] = Field(
        default=None,
        max_length=6,
        description="Chuỗi 3–6 khung hình liên tiếp (base64 data URL) phục vụ xác minh Liveness Detection.",
    )
    request_id: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Khóa định danh idempotency của request quét để chống ghi trùng khi retry.",
    )

    @field_validator("liveness_frames")
    @classmethod
    def _validate_liveness_frames(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return None
        total_chars = 0
        for idx, frame in enumerate(value, start=1):
            if not isinstance(frame, str) or len(frame) < 32:
                raise ValueError(f"Khung hình liveness #{idx} không hợp lệ hoặc bị rỗng.")
            if len(frame) > 3_200_000:
                raise ValueError(f"Khung hình liveness #{idx} vượt quá kích thước cho phép.")
            total_chars += len(frame)
        if total_chars > 12_000_000:
            raise ValueError("Tổng dung lượng chuỗi khung hình xác minh vượt quá giới hạn cho phép.")
        return value


class KioskPairingCodeResponse(BaseModel):
    kiosk_device_id: str
    pairing_code: str
    expires_at: str
    ttl_minutes: int


class FaceScanOutcomeResponse(BaseModel):
    status: Literal[
        "recognition_success",
        "recognition_failed",
        "liveness_failed",
        "liveness_error",
        "system_error",
        "multiple_faces",
        "face_not_found",
        "attendance_blocked",
        "attendance_already_completed",
        "device_disabled",
        "engine_unavailable",
    ]
    recognized: bool
    action: Literal["check_in", "check_out", "none"]
    result: str
    failure_code: Optional[str] = None
    message: str
    employee: Optional[Dict[str, Any]] = None
    attendance: Optional[Dict[str, Any]] = None
    similarity_score: Optional[float] = None
    liveness: Dict[str, Any] = Field(
        default_factory=lambda: {
            "implemented": False,
            "status": "not_checked",
            "score": None,
            "failure_code": None,
            "pad_model_loaded": False,
            "note": "Chưa thực hiện xác minh Liveness Detection.",
        }
    )
    cooldown_seconds: int = 0
    server_time: str
    timezone: Optional[str] = None
    review_status: Optional[str] = "none"
    needs_hr_review: bool = False
    work_classification: Optional[str] = None
    warnings: List[Dict[str, Any]] = Field(default_factory=list)
    warning_rule_codes: List[str] = Field(default_factory=list)
    has_warnings: bool = False
    warning_evaluation_status: Optional[str] = None
    idempotent_replay: bool = False
    request_id: Optional[str] = None

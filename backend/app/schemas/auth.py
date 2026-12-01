from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.schemas.common import RoleEnum


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)


class AuthPublicConfigResponse(BaseModel):
    supabase_auth_enabled: bool
    auth_migration_mode: str
    supabase_url: Optional[str] = None
    supabase_anon_key: Optional[str] = None
    redirect_url: str
    reset_password_redirect_url: str
    invite_expiry_seconds: int
    smtp_configured: bool
    client_ready: bool


class UserProfileResponse(BaseModel):
    user_id: str
    username: str
    employee_id: str
    full_name: str
    role: RoleEnum
    department_id: str
    department_name: str
    position: str
    manager_id: Optional[str] = None
    manager_name: Optional[str] = None
    start_date: str
    annual_leave_balance: float
    used_annual_leave: float
    remaining_annual_leave: float
    employment_status: str
    email: Optional[str] = None
    phone: Optional[str] = None
    must_change_password: bool = False
    auth_user_id: Optional[str] = None
    auth_status: str = "legacy"
    auth_provider: str = "legacy"
    invited_at: Optional[str] = None
    activated_at: Optional[str] = None
    permissions: List[str] = []
    allowed_screens: List[str] = []


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserProfileResponse


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=160)


class CompleteInvitationResponse(BaseModel):
    status: str = "ok"
    message: str
    already_active: bool = False
    user: UserProfileResponse


class SelfProfileUpdateRequest(BaseModel):
    """Strictly allow only safe contact fields; reject extra fields like role/department_id."""
    model_config = ConfigDict(extra="forbid")
    phone: Optional[str] = Field(default=None, max_length=30)


class EmployeeCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: Optional[str] = Field(default=None, max_length=20)
    full_name: str = Field(..., min_length=2, max_length=120)
    department_id: str
    position: str = Field(..., min_length=2, max_length=120)
    manager_id: Optional[str] = None
    start_date: str
    annual_leave_balance: float = Field(default=12.0, ge=0, le=60)
    role: RoleEnum = RoleEnum.employee
    email: Optional[str] = None
    phone: Optional[str] = None
    create_account_and_invite: bool = False

    @field_validator("employee_id", mode="before")
    @classmethod
    def _normalize_optional_employee_id(cls, value):
        if value is None:
            return None
        cleaned = str(value).strip().upper()
        if not cleaned:
            return None
        if len(cleaned) < 3:
            raise ValueError("Mã nhân viên phải có tối thiểu 3 ký tự.")
        return cleaned

    @field_validator("manager_id", "email", "phone", mode="before")
    @classmethod
    def _normalize_blank_strings(cls, value):
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None


class EmployeeUpdateRequest(BaseModel):
    """Strictly forbid unknown/extra fields so callers cannot inject role/permission overrides."""
    model_config = ConfigDict(extra="forbid")
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    department_id: Optional[str] = None
    position: Optional[str] = Field(default=None, min_length=2, max_length=120)
    manager_id: Optional[str] = None
    annual_leave_balance: Optional[float] = Field(default=None, ge=0, le=60)
    role: Optional[RoleEnum] = None
    employment_status: Optional[str] = Field(default=None, pattern="^(active|inactive|terminated)$")
    email: Optional[str] = None
    phone: Optional[str] = None


class AccountCreateRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=120)
    employee_id: str
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    auth_mode: Optional[Literal["supabase_invite", "legacy"]] = None
    role: Optional[RoleEnum] = None
    must_change_password: bool = True


class AccountUpdateRequest(BaseModel):
    role: Optional[RoleEnum] = None
    is_active: Optional[bool] = None
    reset_password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    must_change_password: Optional[bool] = None


class AccountRevokeInvitationRequest(BaseModel):
    delete_pending_auth_user: bool = True
    reason: Optional[str] = Field(default=None, max_length=240)


class LinkExistingAuthUserRequest(BaseModel):
    auth_user_id: str = Field(..., min_length=32, max_length=64)
    confirm_identity_verified: bool = Field(default=False)


class AccountChangeEmailRequest(BaseModel):
    new_email: str = Field(..., min_length=5, max_length=160)
    sync_supabase_auth: bool = True


class MigrationSingleInviteRequest(BaseModel):
    user_id: Optional[str] = None
    employee_id: Optional[str] = None


class MigrationBulkInviteRequest(BaseModel):
    user_ids: List[str] = Field(default_factory=list)
    confirm: bool = False
    max_batch_size: int = Field(default=25, ge=1, le=50)
    delay_ms: int = Field(default=150, ge=0, le=2000)

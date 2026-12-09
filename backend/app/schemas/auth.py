from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)

# ============================================
# REGISTRATION REQUEST
# ============================================

class RegisterRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    full_name: str = Field(
        min_length=1,
        max_length=255
    )

    password: str = Field(
        min_length=12,
        max_length=128
    )

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = str(value).strip().lower()

        if len(normalized) > 255:
            raise ValueError("Email is too long")

        return normalized

    @field_validator("full_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()

        if not normalized:
            raise ValueError("Full name cannot be empty")

        return normalized


# ============================================
# REGISTRATION RESPONSE
# ============================================

class RegisterResponse(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    full_name: str
    role: str
    status: str = "ACTIVE"
    created_at: datetime


# ============================================
# LOGIN REQUEST & TOKEN RESPONSE
# ============================================

class LoginRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(
        min_length=1,
        max_length=128
    )

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return str(value).strip().lower()


class TokenResponse(BaseModel):

    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"  # noqa: S105
    mfa_required: bool = False
    mfa_token: str | None = None


class RefreshRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=16, max_length=256)


class LogoutRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=16, max_length=256)
# ============================================
# ACTIVE SESSIONS
# ============================================

class SessionItem(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    family_id: UUID
    user_agent: str | None = None
    ip_address: str | None = None
    created_at: datetime
    expires_at: datetime


class SessionListResponse(BaseModel):

    sessions: list[SessionItem]
    total_active: int

# ============================================
# MULTI-FACTOR AUTHENTICATION (TOTP)
# ============================================

class MfaSetupRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)


class MfaSetupResponse(BaseModel):

    secret: str
    otpauth_uri: str
    issuer: str = "FinGuard"


class MfaVerifyRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=6, max_length=6)


class MfaDisableRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=6)


class MfaBackupCodesResponse(BaseModel):

    backup_codes: list[str]


class MfaLoginRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    mfa_token: str
    code: str = Field(min_length=6, max_length=32)


# ============================================
# PASSWORD RESET (FORGOT / RESET PASSWORD)
# ============================================

class ForgotPasswordRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return str(value).strip().lower()


class ForgotPasswordResponse(BaseModel):

    message: str


class ResetPasswordRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    reset_token: str = Field(min_length=16, max_length=1024)
    new_password: str = Field(min_length=12, max_length=128)


# ============================================
# ADMIN USER MANAGEMENT
# ============================================



class AdminCreateUserRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=12, max_length=128)
    role: Literal["CUSTOMER", "ADMIN", "FRAUD_ANALYST", "AUDITOR", "COMPLIANCE_OFFICER", "SUPPORT"] = "CUSTOMER"
    status: Literal["ACTIVE", "SUSPENDED", "DISABLED"] = "ACTIVE"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return str(value).strip().lower()

    @field_validator("full_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Full name cannot be empty")
        return cleaned


class AdminUpdateUserRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    role: Literal["CUSTOMER", "ADMIN", "FRAUD_ANALYST", "AUDITOR", "COMPLIANCE_OFFICER", "SUPPORT"] | None = None
    status: Literal["ACTIVE", "SUSPENDED", "DISABLED"] | None = None

    @field_validator("full_name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Full name cannot be empty")
        return cleaned


class AdminResetPasswordRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(min_length=12, max_length=128)


class AdminUserResponse(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    full_name: str
    role: str
    status: str
    mfa_enabled: bool
    created_at: datetime


class LoginHistoryItem(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None = None
    email: str
    ip_address: str | None = None
    user_agent: str | None = None
    success: bool
    failure_reason: str | None = None
    created_at: datetime


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class StepUpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)
    totp_code: str | None = Field(default=None, max_length=32)
    amount_cents: int = Field(gt=0, strict=True)
    destination_account_id: UUID

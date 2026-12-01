from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

OTPPurpose = Literal["login", "verify_email", "reset_password"]


class _EmailModel(BaseModel):
    email: EmailStr

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class RegisterRequest(_EmailModel):
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)


class LoginRequest(_EmailModel):
    password: str = Field(min_length=1, max_length=128)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class ForgotPasswordRequest(_EmailModel):
    pass


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10)
    new_password: str = Field(min_length=8, max_length=128)


class SendOTPRequest(_EmailModel):
    purpose: OTPPurpose = "login"


class VerifyOTPRequest(_EmailModel):
    otp: str = Field(min_length=4, max_length=12)
    purpose: OTPPurpose = "login"

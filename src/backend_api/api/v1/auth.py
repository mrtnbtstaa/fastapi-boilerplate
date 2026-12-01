from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm

from backend_api.core.dependencies import Cache, CurrentUser, DBSession, oauth2_scheme
from backend_api.repositories.user import UserRepository
from backend_api.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SendOTPRequest,
    VerifyOTPRequest,
)
from backend_api.schemas.user import UserRead
from backend_api.services.auth_service import AuthService
from backend_api.utils.response import success

router = APIRouter(prefix="/auth", tags=["Auth"])


def get_auth_service(db: DBSession, cache: Cache) -> AuthService:
    return AuthService(UserRepository(db), cache)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


@router.post("/register")
async def register(payload: RegisterRequest, service: AuthServiceDep):
    user = await service.register(payload)
    return success(UserRead.model_validate(user).model_dump(), "Registered")


@router.post("/login")
async def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    service: AuthServiceDep,
):
    """OAuth2-compatible login (form field ``username`` holds the email)."""
    tokens = await service.login(email=form.username, password=form.password)
    return success(tokens.model_dump(), "Logged in")


@router.post("/login-json")
async def login_json(payload: LoginRequest, service: AuthServiceDep):
    tokens = await service.login(email=payload.email, password=payload.password)
    return success(tokens.model_dump(), "Logged in")


@router.post("/refresh")
async def refresh(payload: RefreshRequest, service: AuthServiceDep):
    tokens = await service.refresh(payload.refresh_token)
    return success(tokens.model_dump(), "Refreshed")


@router.post("/logout")
async def logout(
    service: AuthServiceDep,
    token: Annotated[str, Depends(oauth2_scheme)],
    payload: RefreshRequest | None = None,
):
    await service.logout(token, payload.refresh_token if payload else None)
    return success(None, "Logged out")


@router.post("/forgot-password")
async def forgot_password(payload: ForgotPasswordRequest, service: AuthServiceDep):
    await service.forgot_password(payload.email)
    return success(None, "If the account exists, a reset email was sent")


@router.post("/reset-password")
async def reset_password(payload: ResetPasswordRequest, service: AuthServiceDep):
    await service.reset_password(payload.token, payload.new_password)
    return success(None, "Password reset successfully")


@router.post("/send-otp")
async def send_otp(payload: SendOTPRequest, service: AuthServiceDep):
    await service.send_otp(payload.email, payload.purpose)
    return success(None, "OTP sent")


@router.post("/verify-otp")
async def verify_otp(payload: VerifyOTPRequest, service: AuthServiceDep):
    await service.verify_otp(payload.email, payload.otp, payload.purpose)
    return success(None, "OTP verified")


@router.get("/me")
async def me(current_user: CurrentUser):
    return success(UserRead.model_validate(current_user).model_dump())

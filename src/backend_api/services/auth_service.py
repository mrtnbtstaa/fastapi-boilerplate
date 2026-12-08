import logging
import secrets
import time
from typing import Any

import jwt

from backend_api.core.config import settings
from backend_api.core.redis import CacheService
from backend_api.core.security import (
    REFRESH_TOKEN_TYPE,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    token_blacklist_key,
    verify_password,
)
from backend_api.exceptions.http_exceptions import (
    ConflictError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)
from backend_api.models.user import User
from backend_api.repositories.user import UserRepository
from backend_api.schemas.auth import RegisterRequest, TokenPair
from backend_api.services.audit_service import AuditEventType, AuditService
from backend_api.services.email_service import EmailService

logger = logging.getLogger(__name__)

# Redis key for tracking user's password version (for token invalidation)
USER_PASSWORD_VERSION_KEY = "user:pwd_version:{user_id}"


class AuthService:
    def __init__(self, repo: UserRepository, cache: CacheService):
        self.repo = repo
        self.cache = cache
        self.audit = AuditService(cache)

    # ---------- helpers ----------
    @staticmethod
    def _remaining_ttl(payload: dict[str, Any], fallback: int) -> int:
        exp = payload.get("exp")
        if not exp:
            return fallback
        return max(1, int(exp - time.time()))

    async def _blacklist(self, token: str, ttl: int) -> None:
        await self.cache.set(token_blacklist_key(token), True, ttl=ttl)

    async def _is_blacklisted(self, token: str) -> bool:
        return await self.cache.exists(token_blacklist_key(token))

    async def _get_password_version(self, user_id: int) -> int:
        """Get the current password version for a user."""
        version = await self.cache.get(USER_PASSWORD_VERSION_KEY.format(user_id=user_id))
        return int(version) if version else 0

    async def _increment_password_version(self, user_id: int) -> int:
        """Increment the password version, invalidating all existing refresh tokens."""
        key = USER_PASSWORD_VERSION_KEY.format(user_id=user_id)
        new_version = await self.cache.get(key)
        new_version = (int(new_version) if new_version else 0) + 1
        # Store with no expiry (persistent until next password change)
        await self.cache.set(key, new_version, ttl=86400 * 365)  # 1 year
        return new_version

    async def _issue_tokens(self, user: User) -> TokenPair:
        pwd_version = await self._get_password_version(user.id)
        extra = {"email": user.email, "pwd_version": pwd_version}
        return TokenPair(
            access_token=create_access_token(user.id, extra),
            refresh_token=create_refresh_token(user.id, pwd_version=pwd_version),
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    # ---------- register ----------
    async def register(self, data: RegisterRequest) -> User:
        email = str(data.email).lower()
        if await self.repo.get_by_email(email):
            await self.audit.log_event(
                AuditEventType.USER_REGISTER,
                email=email,
                success=False,
                details={"reason": "email_already_exists"},
            )
            raise ConflictError("Email already registered")

        user = await self.repo.create(
            email=email,
            full_name=data.full_name,
            hashed_password=hash_password(data.password),
            is_active=True,
            is_verified=False,
        )

        await self.audit.log_event(
            AuditEventType.USER_REGISTER,
            user_id=user.id,
            email=email,
            success=True,
        )

        try:
            await self.send_otp(email, purpose="verify_email")
        except Exception:
            logger.exception("Failed to send verification OTP")

        # Re-fetch so relationships (roles) are loaded for serialization.
        return await self.repo.get_by_id(user.id) or user

    # ---------- login ----------
    async def login(self, email: str, password: str) -> TokenPair:
        user = await self.repo.get_by_email(email)
        if user is None or not verify_password(password, user.hashed_password):
            await self.audit.log_event(
                AuditEventType.LOGIN_FAILURE,
                email=email,
                success=False,
                details={"reason": "invalid_credentials"},
            )
            raise UnauthorizedError("Invalid email or password")
        if not user.is_active:
            await self.audit.log_event(
                AuditEventType.LOGIN_FAILURE,
                user_id=user.id,
                email=email,
                success=False,
                details={"reason": "account_disabled"},
            )
            raise UnauthorizedError("Account is disabled")

        await self.audit.log_event(
            AuditEventType.LOGIN_SUCCESS,
            user_id=user.id,
            email=email,
            success=True,
        )
        return await self._issue_tokens(user)

    # ---------- refresh (with rotation) ----------
    async def refresh(self, refresh_token: str) -> TokenPair:
        if await self._is_blacklisted(refresh_token):
            await self.audit.log_event(
                AuditEventType.TOKEN_REFRESH,
                success=False,
                details={"reason": "token_blacklisted"},
            )
            raise UnauthorizedError("Invalid refresh token")

        try:
            payload = decode_token(refresh_token, expected_type=REFRESH_TOKEN_TYPE)
            user_id = int(payload["sub"])
        except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
            await self.audit.log_event(
                AuditEventType.TOKEN_REFRESH,
                success=False,
                details={"reason": "invalid_token"},
            )
            raise UnauthorizedError("Invalid refresh token") from None

        user = await self.repo.get_by_id(user_id)
        if user is None or not user.is_active:
            await self.audit.log_event(
                AuditEventType.TOKEN_REFRESH,
                user_id=user_id,
                success=False,
                details={"reason": "user_not_found_or_disabled"},
            )
            raise UnauthorizedError("User not found or disabled")

        # Check password version to invalidate tokens on password change
        token_pwd_version = payload.get("pwd_version", 0)
        current_pwd_version = await self._get_password_version(user_id)
        if token_pwd_version < current_pwd_version:
            await self.audit.log_event(
                AuditEventType.TOKEN_REFRESH,
                user_id=user_id,
                success=False,
                details={"reason": "password_changed"},
            )
            raise UnauthorizedError("Token invalidated due to password change")

        # Rotate: the presented refresh token can never be used again.
        await self._blacklist(
            refresh_token,
            self._remaining_ttl(payload, settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400),
        )

        await self.audit.log_event(
            AuditEventType.TOKEN_REFRESH,
            user_id=user_id,
            email=user.email,
            success=True,
        )
        return await self._issue_tokens(user)

    # ---------- logout ----------
    async def logout(self, access_token: str) -> None:
        user_id = None
        email = None
        try:
            payload = decode_token(access_token)
            user_id = int(payload.get("sub", 0))
            email = payload.get("email")
        except jwt.InvalidTokenError:
            payload = {}

        if payload:
            await self._blacklist(
                access_token,
                self._remaining_ttl(payload, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60),
            )

        await self.audit.log_event(
            AuditEventType.LOGOUT,
            user_id=user_id,
            email=email,
            success=True,
        )

    # ---------- forgot / reset password ----------
    async def forgot_password(self, email: str) -> None:
        user = await self.repo.get_by_email(email)
        if user is None:
            # Do not reveal whether an account exists, but still log for audit
            await self.audit.log_event(
                AuditEventType.PASSWORD_RESET_REQUEST,
                email=email,
                success=True,  # We return success to avoid account enumeration
                details={"note": "no_account_enumeration"},
            )
            return
        token = secrets.token_urlsafe(32)
        await self.cache.set(f"pwd_reset:{token}", user.id, ttl=15 * 60)
        await EmailService.send_password_reset_email(user.email, token)

        await self.audit.log_event(
            AuditEventType.PASSWORD_RESET_REQUEST,
            user_id=user.id,
            email=user.email,
            success=True,
        )

    async def reset_password(self, token: str, new_password: str) -> None:
        user_id = await self.cache.get(f"pwd_reset:{token}")
        if not user_id:
            await self.audit.log_event(
                AuditEventType.PASSWORD_RESET_COMPLETE,
                success=False,
                details={"reason": "invalid_or_expired_token"},
            )
            raise ValidationError("Invalid or expired reset token")
        user = await self.repo.get_by_id(int(user_id))
        if user is None:
            raise NotFoundError("User not found")
        await self.repo.update(user, hashed_password=hash_password(new_password))
        # Invalidate all existing refresh tokens for this user
        await self._increment_password_version(int(user_id))
        await self.cache.delete(f"pwd_reset:{token}")

        await self.audit.log_event(
            AuditEventType.PASSWORD_RESET_COMPLETE,
            user_id=user.id,
            email=user.email,
            success=True,
        )

    # ---------- OTP ----------
    async def send_otp(self, email: str, purpose: str = "login") -> None:
        email = email.lower()
        otp = "".join(str(secrets.randbelow(10)) for _ in range(settings.OTP_LENGTH))
        await self.cache.set(f"otp:{purpose}:{email}", otp, ttl=settings.OTP_EXPIRE_MINUTES * 60)
        await self.cache.delete(f"otp_attempts:{purpose}:{email}")
        await EmailService.send_otp_email(email, otp, purpose)

        await self.audit.log_event(
            AuditEventType.OTP_SENT,
            email=email,
            success=True,
            details={"purpose": purpose},
        )

    async def verify_otp(self, email: str, otp: str, purpose: str = "login") -> bool:
        email = email.lower()
        key = f"otp:{purpose}:{email}"
        attempts_key = f"otp_attempts:{purpose}:{email}"

        saved = await self.cache.get(key)
        if not saved:
            await self.audit.log_event(
                AuditEventType.OTP_FAILED,
                email=email,
                success=False,
                details={"purpose": purpose, "reason": "expired_or_invalid"},
            )
            raise ValidationError("Invalid or expired OTP")

        if not secrets.compare_digest(str(saved), otp):
            attempts = int(await self.cache.get(attempts_key) or 0) + 1
            await self.cache.set(attempts_key, attempts, ttl=settings.OTP_EXPIRE_MINUTES * 60)
            if attempts >= settings.OTP_MAX_ATTEMPTS:
                await self.cache.delete(key)
                await self.cache.delete(attempts_key)
                await self.audit.log_event(
                    AuditEventType.OTP_FAILED,
                    email=email,
                    success=False,
                    details={"purpose": purpose, "reason": "max_attempts_exceeded"},
                )
                raise ValidationError("Too many invalid OTP attempts")
            await self.audit.log_event(
                AuditEventType.OTP_FAILED,
                email=email,
                success=False,
                details={"purpose": purpose, "reason": "invalid_otp", "attempts": attempts},
            )
            raise ValidationError("Invalid or expired OTP")

        await self.cache.delete(key)
        await self.cache.delete(attempts_key)

        user = None
        if purpose == "verify_email":
            user = await self.repo.get_by_email(email)
            if user is not None and not user.is_verified:
                await self.repo.update(user, is_verified=True)

        await self.audit.log_event(
            AuditEventType.OTP_VERIFIED,
            user_id=user.id if user else None,
            email=email,
            success=True,
            details={"purpose": purpose},
        )

        return True

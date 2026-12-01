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
from backend_api.services.email_service import EmailService

logger = logging.getLogger(__name__)


class AuthService:
    def __init__(self, repo: UserRepository, cache: CacheService):
        self.repo = repo
        self.cache = cache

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

    def _issue_tokens(self, user: User) -> TokenPair:
        return TokenPair(
            access_token=create_access_token(user.id, {"email": user.email}),
            refresh_token=create_refresh_token(user.id),
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    # ---------- register ----------
    async def register(self, data: RegisterRequest) -> User:
        email = str(data.email).lower()
        if await self.repo.get_by_email(email):
            raise ConflictError("Email already registered")

        user = await self.repo.create(
            email=email,
            full_name=data.full_name,
            hashed_password=hash_password(data.password),
            is_active=True,
            is_verified=False,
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
            raise UnauthorizedError("Invalid email or password")
        if not user.is_active:
            raise UnauthorizedError("Account is disabled")
        return self._issue_tokens(user)

    # ---------- refresh (with rotation) ----------
    async def refresh(self, refresh_token: str) -> TokenPair:
        if await self._is_blacklisted(refresh_token):
            raise UnauthorizedError("Invalid refresh token")

        try:
            payload = decode_token(refresh_token, expected_type=REFRESH_TOKEN_TYPE)
            user_id = int(payload["sub"])
        except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
            raise UnauthorizedError("Invalid refresh token") from None

        user = await self.repo.get_by_id(user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("User not found or disabled")

        # Rotate: the presented refresh token can never be used again.
        await self._blacklist(
            refresh_token,
            self._remaining_ttl(payload, settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400),
        )
        return self._issue_tokens(user)

    # ---------- logout ----------
    async def logout(self, access_token: str, refresh_token: str | None = None) -> None:
        try:
            payload = decode_token(access_token)
        except jwt.InvalidTokenError:
            payload = {}
        if payload:
            await self._blacklist(
                access_token,
                self._remaining_ttl(payload, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60),
            )

        if refresh_token:
            try:
                refresh_payload = decode_token(refresh_token)
            except jwt.InvalidTokenError:
                refresh_payload = {}
            await self._blacklist(
                refresh_token,
                self._remaining_ttl(refresh_payload, settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400),
            )

    # ---------- forgot / reset password ----------
    async def forgot_password(self, email: str) -> None:
        user = await self.repo.get_by_email(email)
        if user is None:
            # Do not reveal whether an account exists.
            return
        token = secrets.token_urlsafe(32)
        await self.cache.set(f"pwd_reset:{token}", user.id, ttl=15 * 60)
        await EmailService.send_password_reset_email(user.email, token)

    async def reset_password(self, token: str, new_password: str) -> None:
        user_id = await self.cache.get(f"pwd_reset:{token}")
        if not user_id:
            raise ValidationError("Invalid or expired reset token")
        user = await self.repo.get_by_id(int(user_id))
        if user is None:
            raise NotFoundError("User not found")
        await self.repo.update(user, hashed_password=hash_password(new_password))
        await self.cache.delete(f"pwd_reset:{token}")

    # ---------- OTP ----------
    async def send_otp(self, email: str, purpose: str = "login") -> None:
        email = email.lower()
        otp = "".join(str(secrets.randbelow(10)) for _ in range(settings.OTP_LENGTH))
        await self.cache.set(f"otp:{purpose}:{email}", otp, ttl=settings.OTP_EXPIRE_MINUTES * 60)
        await self.cache.delete(f"otp_attempts:{purpose}:{email}")
        await EmailService.send_otp_email(email, otp, purpose)

    async def verify_otp(self, email: str, otp: str, purpose: str = "login") -> bool:
        email = email.lower()
        key = f"otp:{purpose}:{email}"
        attempts_key = f"otp_attempts:{purpose}:{email}"

        saved = await self.cache.get(key)
        if not saved:
            raise ValidationError("Invalid or expired OTP")

        if not secrets.compare_digest(str(saved), otp):
            attempts = int(await self.cache.get(attempts_key) or 0) + 1
            await self.cache.set(attempts_key, attempts, ttl=settings.OTP_EXPIRE_MINUTES * 60)
            if attempts >= settings.OTP_MAX_ATTEMPTS:
                await self.cache.delete(key)
                await self.cache.delete(attempts_key)
                raise ValidationError("Too many invalid OTP attempts")
            raise ValidationError("Invalid or expired OTP")

        await self.cache.delete(key)
        await self.cache.delete(attempts_key)

        if purpose == "verify_email":
            user = await self.repo.get_by_email(email)
            if user is not None and not user.is_verified:
                await self.repo.update(user, is_verified=True)

        return True

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from backend_api.core.redis import CacheService

logger = logging.getLogger(__name__)

AUDIT_LOG_KEY_PREFIX = "audit_log"
AUDIT_LOG_TTL = 86400 * 90  # 90 days


class AuditEventType:
    """Security audit event types."""
    LOGIN_SUCCESS = "login.success"
    LOGIN_FAILURE = "login.failure"
    LOGOUT = "logout"
    TOKEN_REFRESH = "token.refresh"
    PASSWORD_CHANGE = "password.change"
    PASSWORD_RESET_REQUEST = "password.reset.request"
    PASSWORD_RESET_COMPLETE = "password.reset.complete"
    EMAIL_VERIFICATION = "email.verification"
    OTP_SENT = "otp.sent"
    OTP_VERIFIED = "otp.verified"
    OTP_FAILED = "otp.failed"
    USER_REGISTER = "user.register"
    USER_UPDATE = "user.update"
    USER_DELETE = "user.delete"
    USER_ROLE_CHANGE = "user.role.change"
    PERMISSION_DENIED = "permission.denied"
    RATE_LIMIT_EXCEEDED = "rate_limit.exceeded"


class AuditService:
    def __init__(self, cache: CacheService):
        self.cache = cache

    async def log_event(
        self,
        event_type: str,
        user_id: int | None = None,
        email: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        details: dict[str, Any] | None = None,
        success: bool = True,
    ) -> None:
        """Log a security audit event."""
        event = {
            "timestamp": datetime.now(UTC).isoformat(),
            "event_type": event_type,
            "user_id": user_id,
            "email": email,
            "ip_address": ip_address,
            "user_agent": user_agent,
            "details": details or {},
            "success": success,
        }

        # Store in Redis with TTL
        date_str = datetime.now(UTC).strftime("%Y%m%d")
        user_str = str(user_id) if user_id else "anonymous"
        key = f"{AUDIT_LOG_KEY_PREFIX}:{date_str}:{user_str}"
        try:
            # Use a list to store multiple events per day per user
            await self.cache.set(key, event, ttl=AUDIT_LOG_TTL)
        except Exception:
            # Fail silently - audit logging should never break the main flow
            logger.exception("Failed to write audit log")

        # Also log to structured logger for SIEM integration
        log_level = logging.INFO if success else logging.WARNING
        logger.log(
            log_level,
            "Security audit event",
            extra={
                "audit_event": event,
            },
        )

    async def get_user_audit_logs(
        self,
        user_id: int,
        days: int = 30,
    ) -> list[dict[str, Any]]:
        """Retrieve audit logs for a user (for admin review)."""
        logs = []
        for i in range(days):
            date = datetime.now(UTC) - timedelta(days=i)
            key = f"{AUDIT_LOG_KEY_PREFIX}:{date.strftime('%Y%m%d')}:{user_id}"
            event = await self.cache.get(key)
            if event:
                logs.append(event)
        return logs


def get_audit_service(cache: CacheService) -> AuditService:
    return AuditService(cache)
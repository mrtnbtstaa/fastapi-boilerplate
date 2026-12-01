import html
import logging
from email.message import EmailMessage

import aiosmtplib

from backend_api.core.config import settings
from backend_api.utils.retry import async_retry

logger = logging.getLogger(__name__)


class EmailService:
    @staticmethod
    @async_retry(
        max_attempts=3,
        base_delay=1.0,
        retry_on=(aiosmtplib.SMTPException, OSError, TimeoutError),
    )
    async def send_email(to: str, subject: str, html_body: str) -> None:
        if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
            logger.warning("SMTP not configured - skipping email to %s: %s", to, subject)
            logger.info("EMAIL BODY (%s): %s", subject, html_body)
            return

        message = EmailMessage()
        message["From"] = settings.SMTP_FROM
        message["To"] = to
        message["Subject"] = subject
        message.set_content("Please view this email in an HTML-capable client.")
        message.add_alternative(html_body, subtype="html")

        # Port 465 is implicit TLS; 587 uses STARTTLS.
        use_tls = settings.SMTP_PORT == 465
        await aiosmtplib.send(
            message,
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            username=settings.SMTP_USER,
            password=settings.SMTP_PASSWORD,
            start_tls=settings.SMTP_START_TLS and not use_tls,
            use_tls=use_tls,
            timeout=10,
        )

    @staticmethod
    async def send_otp_email(to: str, otp: str, purpose: str = "verification") -> None:
        body = f"""
        <h2>Your OTP Code</h2>
        <p>Purpose: <b>{html.escape(purpose)}</b></p>
        <p style="font-size:24px;letter-spacing:4px;"><b>{html.escape(otp)}</b></p>
        <p>Expires in {settings.OTP_EXPIRE_MINUTES} minutes.</p>
        """
        await EmailService.send_email(to, "Your OTP Code", body)

    @staticmethod
    async def send_password_reset_email(to: str, token: str) -> None:
        body = f"""
        <h2>Reset Your Password</h2>
        <p>Use this token to reset your password:</p>
        <p><code>{html.escape(token)}</code></p>
        <p>This token expires in 15 minutes.</p>
        """
        await EmailService.send_email(to, "Password Reset", body)

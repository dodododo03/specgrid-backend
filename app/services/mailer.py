"""Outgoing e-mail.

Which backend is used (decided from settings, in this order):
  MAIL_OUTBOX_DIR set   -> write each message as a .eml file there (dev / e2e: read the code from the file)
  SMTP_HOST set         -> send over SMTP with STARTTLS (production: Gmail with an 앱 비밀번호)
  neither, APP_ENV=local -> print the message to the server log (handy while developing)
  neither, otherwise    -> refuse: mail is not configured (never log reset codes on a real server)
"""

import logging
import smtplib
import ssl
import time
import uuid
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)


class MailNotConfiguredError(RuntimeError):
    pass


def is_configured() -> bool:
    return bool(settings.mail_outbox_dir or settings.smtp_host or settings.app_env == "local")


def _build(to: str, subject: str, body: str) -> EmailMessage:
    msg = EmailMessage()
    sender = settings.smtp_username or "no-reply@specgrid.local"
    msg["From"] = formataddr((settings.mail_from_name, sender))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    msg.set_content(body)
    return msg


def send(to: str, subject: str, body: str) -> None:
    msg = _build(to, subject, body)
    if settings.mail_outbox_dir:
        outbox = Path(settings.mail_outbox_dir)
        outbox.mkdir(parents=True, exist_ok=True)
        (outbox / f"{time.time_ns()}-{uuid.uuid4().hex[:8]}.eml").write_bytes(bytes(msg))
        return
    if settings.smtp_host:
        context = ssl.create_default_context()
        # Fixed ASCII EHLO name: the default is the machine name, which can be non-ASCII
        # (e.g. a Korean Windows PC name) and makes smtplib fail before anything is sent.
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, local_hostname="specgrid", timeout=20) as smtp:
            smtp.starttls(context=context)
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(msg)
        return
    if settings.app_env == "local":
        logger.warning("[mail not configured - local only] To: %s | %s\n%s", to, subject, body)
        return
    raise MailNotConfiguredError("SMTP_HOST is not set")


def send_quietly(to: str, subject: str, body: str) -> None:
    """For background tasks: a failed send is logged, never raised (the response already went out)."""
    try:
        send(to, subject, body)
    except Exception:
        logger.exception("failed to send mail (subject=%r)", subject)

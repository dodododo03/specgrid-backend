"""아이디 찾기, 비밀번호 찾기(메일 인증코드로 재설정), 비밀번호 변경.

Password reset state lives only in Redis:
  specgrid:pwreset:code:{sha256(email)}     hash {code: HMAC(email+code), attempts: n}, expires in 10 min
  specgrid:pwreset:cooldown:{sha256(email)} 1, for 60 s after a code was requested (no mail flooding)
  specgrid:pwreset:ip:{sha256(ip)}          request counter per hour
The code itself is never stored, only an HMAC of it, so a Redis dump can't be used to reset passwords.

"Is this email registered?" must not leak from the reset request: unknown emails get the same
response (and the same cooldown) as real ones; the mail just isn't sent.
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass

import redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError, NotFoundError, ServiceUnavailableError, TooManyRequestsError
from app.core.security import hash_password, verify_password
from app.models import User
from app.models.enums import UserStatus
from app.schemas.user import TokenResponse
from app.services import mailer, rate_limit
from app.services.account_service import WRONG_PASSWORD, WrongPasswordError
from app.services.auth_service import _issue_tokens
from app.services.login_limiter import LoginLimiter
from app.services.redis_guard import redis_guard
from app.services.token_store import TokenStore

_PREFIX = "specgrid:pwreset"
INVALID_CODE = "인증코드가 올바르지 않거나 만료되었습니다. 인증코드를 다시 받아 주세요."
REQUEST_SENT = "가입된 이메일이라면 인증코드를 보냈습니다. 메일함(스팸함 포함)을 확인해 주세요."


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _code_key(email: str) -> str:
    return f"{_PREFIX}:code:{_sha(email)}"


def _code_mac(email: str, code: str) -> str:
    return hmac.new(settings.jwt_secret_key.encode(), f"pwreset:{email}:{code}".encode(), hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ 아이디 찾기


def mask_email(email: str) -> str:
    """dkdki0917@gmail.com -> dk*******@g****.com: enough for the owner to recognise, not to harvest."""
    local, _, domain = email.partition("@")
    keep = 1 if len(local) <= 3 else 2
    name, dot, tld = domain.rpartition(".")
    if not dot:  # no dot in the domain (shouldn't happen with validated emails)
        name, tld = domain, ""
    masked_domain = (name[:1] + "*" * max(len(name) - 1, 1)) + (f".{tld}" if dot else "")
    return local[:keep] + "*" * max(len(local) - keep, 1) + "@" + masked_domain


def find_email(db: Session, nickname: str) -> str:
    user = db.scalar(select(User).where(User.nickname == nickname.strip(), User.status == UserStatus.ACTIVE))
    if user is None:
        raise NotFoundError("해당 닉네임으로 가입된 계정이 없습니다.")
    return mask_email(user.email)


# ------------------------------------------------------------------ 비밀번호 찾기


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    body: str


def _reset_mail(to: str, nickname: str, code: str) -> Mail:
    minutes = settings.password_reset_code_minutes
    body = (
        f"{nickname}님, 안녕하세요. SpecGrid입니다.\n\n"
        f"비밀번호 재설정 인증코드: {code}\n\n"
        f"이 코드는 {minutes}분 동안만 쓸 수 있어요. 비밀번호 찾기 화면에 입력하고 새 비밀번호를 정해 주세요.\n\n"
        "본인이 요청하지 않았다면 이 메일은 무시하셔도 됩니다. 코드를 입력하지 않으면 비밀번호는 바뀌지 않아요.\n"
        "인증코드는 누구에게도 알려 주지 마세요. SpecGrid는 인증코드를 먼저 물어보지 않습니다.\n"
    )
    return Mail(to=to, subject=f"[SpecGrid] 비밀번호 재설정 인증코드 {code}", body=body)


def request_reset(db: Session, client: redis.Redis, email: str, client_ip: str) -> Mail | None:
    """Create a code for this email. Returns the mail to send, or None for an unknown email."""
    if not mailer.is_configured():
        raise ServiceUnavailableError("지금은 메일을 보낼 수 없습니다. 잠시 후 다시 시도해 주세요.")
    email = _normalize_email(email)
    rate_limit.hit(
        client, f"{_PREFIX}:ip:{_sha(client_ip)}", settings.password_reset_requests_per_ip, 3600,
        "인증코드 요청이 너무 많습니다. {minutes}분 후 다시 시도해 주세요.",
    )
    cooldown = settings.password_reset_resend_seconds
    with redis_guard():
        if not client.set(f"{_PREFIX}:cooldown:{_sha(email)}", 1, nx=True, ex=cooldown):
            wait = max(1, client.ttl(f"{_PREFIX}:cooldown:{_sha(email)}"))
            raise TooManyRequestsError(f"인증코드는 {wait}초 후에 다시 받을 수 있어요.", retry_after_seconds=wait)

    user = db.scalar(select(User).where(User.email == email, User.status == UserStatus.ACTIVE))
    if user is None:
        return None
    code = f"{secrets.randbelow(1_000_000):06d}"
    with redis_guard():
        pipe = client.pipeline(transaction=True)
        pipe.delete(_code_key(email))  # a new code replaces the old one (and its attempt count)
        pipe.hset(_code_key(email), mapping={"mac": _code_mac(email, code), "attempts": 0})
        pipe.expire(_code_key(email), settings.password_reset_code_minutes * 60)
        pipe.execute()
    return _reset_mail(user.email, user.nickname, code)


def confirm_reset(
    db: Session, client: redis.Redis, store: TokenStore, limiter: LoginLimiter, email: str, code: str, new_password: str
) -> None:
    email = _normalize_email(email)
    key = _code_key(email)
    with redis_guard():
        attempts = client.hincrby(key, "attempts", 1)
        mac = client.hget(key, "mac")
        if mac is None:  # no code (expired / never requested): HINCRBY just created a stray key
            client.delete(key)
            raise AppError(INVALID_CODE)
        if attempts > settings.password_reset_max_attempts:
            client.delete(key)
            raise AppError("인증코드를 너무 많이 틀렸습니다. 인증코드를 다시 받아 주세요.")
        if not hmac.compare_digest(str(mac), _code_mac(email, code)):  # client uses decode_responses
            left = settings.password_reset_max_attempts - attempts
            if left <= 0:
                client.delete(key)
                raise AppError("인증코드를 너무 많이 틀렸습니다. 인증코드를 다시 받아 주세요.")
            raise AppError(f"인증코드가 올바르지 않습니다. (남은 시도 {left}회)")
        if not client.delete(key):  # someone else used it at the same moment: one code, one reset
            raise AppError(INVALID_CODE)

    user = db.scalar(select(User).where(User.email == email, User.status == UserStatus.ACTIVE))
    if user is None:
        raise AppError(INVALID_CODE)
    user.password_hash = hash_password(new_password)
    db.commit()
    store.bump_generation(user.id)  # whoever was logged in with the old password is logged out
    limiter.reset(email)  # the owner proved themselves: lift a login lock caused by guessing


# ------------------------------------------------------------------ 비밀번호 변경 (logged in)


def change_password(
    db: Session, store: TokenStore, limiter: LoginLimiter, user: User, current: str, new: str, client_ip: str
) -> TokenResponse:
    limiter.ensure_allowed(user.email, client_ip)  # same budget as login: no password oracle
    if not verify_password(current, user.password_hash):
        limiter.record_failure(user.email, client_ip)
        raise WrongPasswordError(WRONG_PASSWORD)
    if current == new:
        raise AppError("새 비밀번호가 지금 비밀번호와 같습니다.")
    user.password_hash = hash_password(new)
    db.commit()
    store.bump_generation(user.id)  # other devices are logged out...
    return _issue_tokens(store, user.id)  # ...this one gets fresh tokens and stays logged in

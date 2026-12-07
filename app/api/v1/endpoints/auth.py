import hashlib
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Query, Response, status

from app.api.deps import ClientIp, CurrentAuth, DbSession, LoginLimiterDep, RedisClient, TokenStoreDep
from app.core.config import settings
from app.schemas.user import (
    AvailabilityResponse,
    FindEmailRequest,
    FindEmailResponse,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    SignupRequest,
    TokenResponse,
    UserMe,
)
from app.services import auth_service, mailer, password_service, rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/signup", response_model=UserMe, status_code=status.HTTP_201_CREATED, summary="회원가입")
def signup(data: SignupRequest, db: DbSession):
    return auth_service.signup(db, data)


@router.get(
    "/availability",
    response_model=AvailabilityResponse,
    summary="회원가입 중복 확인 (이메일 또는 닉네임)",
    description=(
        "email 또는 nickname 중 하나만 보내세요. 형식이 틀리면 available=false와 이유를 돌려줍니다. "
        "가입 여부를 알려 주는 API라서 같은 IP에서 10분에 60회까지만 허용합니다(초과 시 429)."
    ),
)
def check_availability(
    db: DbSession,
    redis_client: RedisClient,
    ip: ClientIp,
    email: Annotated[str | None, Query(max_length=255)] = None,
    nickname: Annotated[str | None, Query(max_length=60)] = None,
):
    rate_limit.hit(
        redis_client,
        f"specgrid:availability:ip:{hashlib.sha256(ip.encode()).hexdigest()}",
        settings.availability_checks_per_ip,
        settings.availability_window_minutes * 60,
        "중복 확인 요청이 너무 많습니다. {minutes}분 후 다시 시도해 주세요.",
    )
    return auth_service.check_availability(db, email=email, nickname=nickname)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="로그인 (access/refresh 토큰 발급)",
    description="같은 이메일로 5회, 같은 IP에서 30회 실패하면 15분간 429를 반환합니다.",
)
def login(data: LoginRequest, db: DbSession, store: TokenStoreDep, limiter: LoginLimiterDep, ip: ClientIp):
    return auth_service.login(db, data, store, limiter, ip)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="토큰 재발급 (refresh 토큰은 1회용)",
    description="이미 사용한 refresh 토큰을 다시 보내면 탈취로 간주해 모든 기기에서 로그아웃됩니다.",
)
def refresh(data: RefreshRequest, db: DbSession, store: TokenStoreDep):
    return auth_service.refresh(db, data.refresh_token, store)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="로그아웃 (현재 기기)")
def logout(auth: CurrentAuth, store: TokenStoreDep, data: LogoutRequest | None = None) -> Response:
    auth_service.logout(store, auth.claims, data.refresh_token if data else None)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT, summary="모든 기기에서 로그아웃")
def logout_all(auth: CurrentAuth, store: TokenStoreDep) -> Response:
    auth_service.logout_all(store, auth.user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/find-email",
    response_model=FindEmailResponse,
    summary="아이디(이메일) 찾기",
    description=(
        "닉네임으로 가입한 로그인 이메일을 일부 가려서 알려 줍니다(예: dk*******@g****.com). "
        "없는 닉네임이면 404. 같은 IP에서 10분에 10회까지(초과 시 429)."
    ),
)
def find_email(data: FindEmailRequest, db: DbSession, redis_client: RedisClient, ip: ClientIp):
    rate_limit.hit(
        redis_client,
        f"specgrid:find_email:ip:{hashlib.sha256(ip.encode()).hexdigest()}",
        settings.find_email_per_ip,
        settings.find_email_window_minutes * 60,
        "아이디 찾기 요청이 너무 많습니다. {minutes}분 후 다시 시도해 주세요.",
    )
    return FindEmailResponse(masked_email=password_service.find_email(db, data.nickname))


@router.post(
    "/password-reset/request",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="비밀번호 찾기 ① 인증코드 메일 받기",
    description=(
        "가입한 이메일로 6자리 인증코드(10분 유효)를 보냅니다. 가입 여부가 드러나지 않도록 없는 이메일도 "
        "같은 응답을 받습니다. 같은 이메일은 60초에 한 번, 같은 IP는 1시간에 10회까지(초과 시 429)."
    ),
)
def request_password_reset(
    data: PasswordResetRequest, db: DbSession, redis_client: RedisClient, ip: ClientIp, tasks: BackgroundTasks
):
    mail = password_service.request_reset(db, redis_client, data.email, ip)
    if mail is not None:
        # Sent after the response: the answer takes the same time whether or not the email exists.
        tasks.add_task(mailer.send_quietly, mail.to, mail.subject, mail.body)
    return MessageResponse(message=password_service.REQUEST_SENT)


@router.post(
    "/password-reset/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="비밀번호 찾기 ② 인증코드 확인 + 새 비밀번호 설정",
    description=(
        "인증코드가 맞으면 비밀번호를 바꾸고 모든 기기에서 로그아웃시킵니다. 코드는 한 번만 쓸 수 있고 "
        "5번 틀리면 폐기됩니다(다시 받아야 함). 틀리면 400."
    ),
)
def confirm_password_reset(
    data: PasswordResetConfirm, db: DbSession, redis_client: RedisClient, store: TokenStoreDep,
    limiter: LoginLimiterDep,
) -> Response:
    password_service.confirm_reset(db, redis_client, store, limiter, data.email, data.code, data.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

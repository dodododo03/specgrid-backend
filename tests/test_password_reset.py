"""아이디 찾기, 비밀번호 찾기 (메일 인증코드), 비밀번호 변경."""

import re

import pytest

from app.core.config import settings
from app.services import mailer
from app.services.password_service import mask_email
from tests.conftest import API, signup_and_login

EMAIL, NICK, PW = "owner@specgrid.kr", "주인장", "Passw0rd!"
NEW_PW = "NewPassw0rd"


@pytest.fixture
def outbox(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append({"to": to, "subject": subject, "body": body}))
    return sent


def code_from(mail: dict) -> str:
    return re.search(r"인증코드: (\d{6})", mail["body"]).group(1)


def request_code(client, email=EMAIL):
    return client.post(f"{API}/auth/password-reset/request", json={"email": email})


def confirm(client, code, email=EMAIL, new_password=NEW_PW):
    return client.post(f"{API}/auth/password-reset/confirm",
                       json={"email": email, "code": code, "new_password": new_password})


def login(client, password, email=EMAIL):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


# ------------------------------------------------------------------ 아이디 찾기


@pytest.mark.parametrize(
    "email, masked",
    [
        ("dkdki0917@gmail.com", "dk*******@g****.com"),
        ("abc@naver.com", "a**@n****.com"),
        ("a@b.kr", "a*@b*.kr"),
        ("long.name@mail.co.kr", "lo*******@m******.kr"),
    ],
)
def test_mask_email(email, masked):
    assert mask_email(email) == masked


def test_find_email_by_nickname(client):
    signup_and_login(client, EMAIL, NICK)
    r = client.post(f"{API}/auth/find-email", json={"nickname": f" {NICK} "})
    assert r.status_code == 200
    assert r.json() == {"masked_email": "ow***@s*******.kr"}


def test_find_email_unknown_nickname(client):
    r = client.post(f"{API}/auth/find-email", json={"nickname": "없는사람"})
    assert r.status_code == 404
    assert "가입된 계정이 없습니다" in r.json()["message"]


def test_find_email_withdrawn_member_is_not_found(client):
    headers = signup_and_login(client, EMAIL, NICK)
    assert client.post(f"{API}/users/me/withdraw", json={"password": PW}, headers=headers).status_code == 204
    assert client.post(f"{API}/auth/find-email", json={"nickname": NICK}).status_code == 404


def test_find_email_is_rate_limited_per_ip(client):
    for _ in range(settings.find_email_per_ip):
        client.post(f"{API}/auth/find-email", json={"nickname": "누구"})
    r = client.post(f"{API}/auth/find-email", json={"nickname": "누구"})
    assert r.status_code == 429 and "Retry-After" in r.headers


# ------------------------------------------------------------------ 비밀번호 찾기


def test_full_reset_flow_logs_out_everywhere(client, outbox):
    old_headers = signup_and_login(client, EMAIL, NICK)
    r = request_code(client, " OWNER@SpecGrid.kr ")
    assert r.status_code == 202 and "인증코드를 보냈습니다" in r.json()["message"]
    assert len(outbox) == 1 and outbox[0]["to"] == EMAIL and NICK in outbox[0]["body"]

    assert confirm(client, code_from(outbox[0])).status_code == 204
    assert login(client, PW).status_code == 401
    assert login(client, NEW_PW).status_code == 200
    assert client.get(f"{API}/users/me", headers=old_headers).status_code == 401  # old session revoked


def test_unknown_email_gets_same_answer_and_no_mail(client, outbox):
    r = request_code(client, "nobody@specgrid.kr")
    assert r.status_code == 202 and "인증코드를 보냈습니다" in r.json()["message"]
    assert outbox == []


def test_code_is_single_use(client, outbox):
    signup_and_login(client, EMAIL, NICK)
    request_code(client)
    code = code_from(outbox[0])
    assert confirm(client, code).status_code == 204
    r = confirm(client, code, new_password="Another1pw")
    assert r.status_code == 400 and "다시 받아" in r.json()["message"]
    assert login(client, NEW_PW).status_code == 200


def test_wrong_code_counts_down_then_code_is_destroyed(client, outbox):
    signup_and_login(client, EMAIL, NICK)
    request_code(client)
    code = code_from(outbox[0])
    wrong = "000000" if code != "000000" else "111111"
    for left in range(settings.password_reset_max_attempts - 1, 0, -1):
        r = confirm(client, wrong)
        assert r.status_code == 400 and f"남은 시도 {left}회" in r.json()["message"]
    r = confirm(client, wrong)
    assert r.status_code == 400 and "너무 많이 틀렸습니다" in r.json()["message"]
    # Even the right code no longer works: it was thrown away.
    assert confirm(client, code).status_code == 400
    assert login(client, PW).status_code == 200


def test_code_without_request_is_rejected(client):
    signup_and_login(client, EMAIL, NICK)
    assert confirm(client, "123456").status_code == 400


def test_code_for_another_email_does_not_work(client, outbox):
    signup_and_login(client, EMAIL, NICK)
    signup_and_login(client, "other@specgrid.kr", "다른사람")
    request_code(client)
    r = confirm(client, code_from(outbox[0]), email="other@specgrid.kr")
    assert r.status_code == 400


def test_new_code_replaces_old_one(client, outbox, redis_client):
    signup_and_login(client, EMAIL, NICK)
    request_code(client)
    for key in redis_client.scan_iter("specgrid:pwreset:cooldown:*"):
        redis_client.delete(key)  # skip the 60 s wait
    request_code(client)
    first, second = code_from(outbox[0]), code_from(outbox[1])
    if first != second:
        assert confirm(client, first).status_code == 400
    assert confirm(client, second).status_code == 204


def test_resend_cooldown(client, outbox):
    signup_and_login(client, EMAIL, NICK)
    assert request_code(client).status_code == 202
    r = request_code(client)
    assert r.status_code == 429 and "초 후에 다시" in r.json()["message"]
    assert len(outbox) == 1
    # Unknown emails get the same cooldown, so it can't tell registered addresses apart.
    request_code(client, "ghost@specgrid.kr")
    assert request_code(client, "ghost@specgrid.kr").status_code == 429


@pytest.mark.parametrize("code", ["12345", "abcdef", "1234567"])
def test_code_format_is_validated(client, code):
    assert confirm(client, code).status_code == 422


def test_new_password_rules_apply(client, outbox):
    signup_and_login(client, EMAIL, NICK)
    request_code(client)
    assert confirm(client, code_from(outbox[0]), new_password="onlyletters").status_code == 422


def test_reset_lifts_login_lock(client, outbox):
    signup_and_login(client, EMAIL, NICK)
    for _ in range(settings.login_max_attempts_per_email):
        login(client, "Wrong1pass")
    assert login(client, PW).status_code == 429
    request_code(client)
    assert confirm(client, code_from(outbox[0])).status_code == 204
    assert login(client, NEW_PW).status_code == 200


def test_mail_not_configured_in_production(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "mail_outbox_dir", "")
    r = request_code(client)
    assert r.status_code == 503


def test_outbox_dir_backend_writes_eml(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "mail_outbox_dir", str(tmp_path))
    mailer.send("x@specgrid.kr", "[SpecGrid] 제목", "본문 인증코드: 123456")
    files = list(tmp_path.glob("*.eml"))
    assert len(files) == 1
    from email import policy
    from email.parser import BytesParser

    msg = BytesParser(policy=policy.default).parsebytes(files[0].read_bytes())
    assert msg["To"] == "x@specgrid.kr" and msg["Subject"] == "[SpecGrid] 제목"
    assert "123456" in msg.get_content()


# ------------------------------------------------------------------ 비밀번호 변경


def change(client, headers, current, new):
    return client.put(f"{API}/users/me/password", json={"current_password": current, "new_password": new},
                      headers=headers)


def test_change_password_keeps_this_device_and_logs_out_others(client):
    headers = signup_and_login(client, EMAIL, NICK)
    other_device = {"Authorization": f"Bearer {login(client, PW).json()['access_token']}"}
    r = change(client, headers, PW, NEW_PW)
    assert r.status_code == 200
    new_headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get(f"{API}/users/me", headers=new_headers).status_code == 200
    assert client.get(f"{API}/users/me", headers=other_device).status_code == 401
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401
    assert login(client, PW).status_code == 401
    assert login(client, NEW_PW).status_code == 200
    refreshed = client.post(f"{API}/auth/refresh", json={"refresh_token": r.json()["refresh_token"]})
    assert refreshed.status_code == 200


def test_change_password_wrong_current(client):
    headers = signup_and_login(client, EMAIL, NICK)
    r = change(client, headers, "Wrong1pass", NEW_PW)
    assert r.status_code == 400 and r.json()["code"] == "wrong_password"
    assert login(client, PW).status_code == 200


def test_change_password_same_as_current(client):
    headers = signup_and_login(client, EMAIL, NICK)
    r = change(client, headers, PW, PW)
    assert r.status_code == 400 and "같습니다" in r.json()["message"]


def test_change_password_rules_and_auth(client):
    headers = signup_and_login(client, EMAIL, NICK)
    assert change(client, headers, PW, "short1").status_code == 422
    assert change(client, {}, PW, NEW_PW).status_code == 401


def test_change_password_wrong_guesses_are_limited(client):
    headers = signup_and_login(client, EMAIL, NICK)
    for _ in range(settings.login_max_attempts_per_email):
        change(client, headers, "Wrong1pass", NEW_PW)
    assert change(client, headers, PW, NEW_PW).status_code == 429

import * as api from "../api.js";
import { icon } from "../icons.js";
import { esc, toast } from "../ui.js";
import { navigate } from "../app.js";
import { section } from "./common.js";

// Only follow in-app paths ("/sell"), never another site ("//evil.com" or "https://...").
function safeNext(next) {
  return typeof next === "string" && /^\/(?!\/)[\w\-/?=&%.]*$/.test(next) ? next : "/";
}

function shell(title, eyebrow, body, foot) {
  const el = section("page-wrap workspace auth-page");
  el.innerHTML = `
    <div class="auth-card panel">
      <div class="auth-brand"><span class="brand-mark"><i></i><i></i><i></i><i></i></span></div>
      <p class="eyebrow">${eyebrow}</p>
      <h1>${title}</h1>
      ${body}
      <p class="auth-foot muted">${foot}</p>
    </div>`;
  return el;
}

// Password input with a show/hide (eye) button.
function passwordInput(name, autocomplete, attrs = "") {
  return `<div class="pw-wrap">
    <input id="f-${name}" name="${name}" type="password" autocomplete="${autocomplete}" ${attrs}>
    <button type="button" class="pw-toggle" data-pw-toggle="${name}" aria-label="비밀번호 보기" aria-pressed="false" title="비밀번호 보기">${icon("eye", 17)}</button>
  </div>`;
}

function bindPasswordToggles(el, form = el.querySelector("form")) {
  el.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-pw-toggle]");
    if (!btn) return;
    const input = el.querySelector(`input[name="${btn.dataset.pwToggle}"]`);
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    btn.innerHTML = icon(show ? "eyeOff" : "eye", 17);
    btn.setAttribute("aria-pressed", String(show));
    btn.setAttribute("aria-label", show ? "비밀번호 숨기기" : "비밀번호 보기");
    btn.title = btn.getAttribute("aria-label");
    const pos = input.value.length; // keep typing at the end
    input.focus();
    try {
      input.setSelectionRange(pos, pos);
    } catch {
      /* some input types don't support selection */
    }
  });
  // Hide any revealed password on submit so it isn't left on screen or saved as plain text.
  form.addEventListener(
    "submit",
    () => {
      el.querySelectorAll("[data-pw-toggle]").forEach((b) => {
        if (el.querySelector(`input[name="${b.dataset.pwToggle}"]`).type === "text") b.click();
      });
    },
    true,
  );
}

function setError(el, msg) {
  const box = el.querySelector("[data-error]");
  box.textContent = msg || "";
  box.hidden = !msg;
}

export function renderLogin({ query }) {
  const next = safeNext(query.next);
  if (api.isLoggedIn()) {
    setTimeout(() => navigate(next));
  }
  const el = shell(
    "다시 오신 걸 환영해요",
    "SIGN IN",
    `<form class="form-stack" novalidate>
      <label class="field"><span>이메일</span><input name="email" type="email" autocomplete="email" required placeholder="you@example.com"></label>
      <div class="field"><label for="f-password">비밀번호</label>${passwordInput("password", "current-password", 'required placeholder="비밀번호"')}</div>
      <p class="form-error" data-error role="alert" hidden></p>
      <button class="btn full" type="submit">로그인 ${icon("arrowRight", 16)}</button>
    </form>
    <p class="auth-help"><a class="link" href="#/find-id">아이디 찾기</a><span aria-hidden="true">|</span><a class="link" href="#/reset-password">비밀번호 찾기</a></p>`,
    `아직 계정이 없나요? <a class="link" href="#/signup?next=${encodeURIComponent(next)}">회원가입</a>`,
  );
  const form = el.querySelector("form");
  bindPasswordToggles(el);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = form.email.value.trim();
    const password = form.password.value;
    if (!email || !password) return setError(el, "이메일과 비밀번호를 입력해 주세요.");
    const btn = form.querySelector('button[type="submit"]');
    btn.disabled = true;
    setError(el, "");
    try {
      const me = await api.login(email, password);
      toast(`${me?.nickname || ""}님, 반가워요!`, "success");
      navigate(next);
    } catch (err) {
      // 429 = too many failures (account locked for a while), 401 = wrong email/password
      setError(el, err.message);
      form.password.select();
    } finally {
      if (btn.isConnected) btn.disabled = false;
    }
  });
  setTimeout(() => form.email.focus());
  return { el };
}

const NICK_RE = /^[가-힣A-Za-z0-9_]+$/;

export function renderSignup({ query }) {
  const next = safeNext(query.next);
  const el = shell(
    "스펙그리드 시작하기",
    "CREATE ACCOUNT",
    `<form class="form-stack" novalidate>
      <div class="field"><label for="f-email">이메일</label>
        <div class="check-row"><input id="f-email" name="email" type="email" autocomplete="email" required maxlength="255" placeholder="you@example.com" aria-describedby="hint-email">
          <button type="button" class="btn btn-secondary" data-check="email">중복 확인</button></div>
        <p class="field-hint" id="hint-email" data-hint="email" aria-live="polite"></p></div>
      <div class="field"><label for="f-nickname">닉네임 <em class="muted">2~30자, 한글·영문·숫자·_</em></label>
        <div class="check-row"><input id="f-nickname" name="nickname" autocomplete="nickname" required minlength="2" maxlength="30" placeholder="예: 그래픽카드장인" aria-describedby="hint-nickname">
          <button type="button" class="btn btn-secondary" data-check="nickname">중복 확인</button></div>
        <p class="field-hint" id="hint-nickname" data-hint="nickname" aria-live="polite"></p></div>
      <div class="field"><label for="f-password">비밀번호 <em class="muted">8자 이상, 영문+숫자</em></label>${passwordInput("password", "new-password", 'required minlength="8" maxlength="128"')}</div>
      <div class="field"><label for="f-password2">비밀번호 확인</label>${passwordInput("password2", "new-password", "required")}</div>
      <ul class="pw-rules" data-rules>
        <li data-rule="len">8자 이상</li><li data-rule="alpha">영문 포함</li><li data-rule="digit">숫자 포함</li><li data-rule="same">확인과 일치</li>
      </ul>
      <fieldset class="consent">
        <legend class="sr-only">약관 동의</legend>
        <label class="consent-all"><input type="checkbox" data-agree-all> <b>전체 동의</b></label>
        <label><input type="checkbox" name="over_14" data-agree> <span><em class="req">[필수]</em> 만 14세 이상입니다</span></label>
        <div class="consent-row"><label><input type="checkbox" name="agree_terms" data-agree> <span><em class="req">[필수]</em> 이용약관 동의</span></label>
          <a class="link small" href="#/terms" target="_blank" rel="noopener">보기</a></div>
        <div class="consent-row"><label><input type="checkbox" name="agree_privacy" data-agree> <span><em class="req">[필수]</em> 개인정보 수집·이용 동의</span></label>
          <a class="link small" href="#/privacy" target="_blank" rel="noopener">전문 보기</a></div>
        <details class="consent-detail">
          <summary>수집·이용 내용 요약</summary>
          <dl>
            <div><dt>목적</dt><dd>회원 식별·관리, 중고거래 중개(상품 등록·채팅·거래), 부정 이용 방지</dd></div>
            <div><dt>항목</dt><dd>이메일, 비밀번호, 닉네임 (선택: 프로필 사진)</dd></div>
            <div><dt>보유 기간</dt><dd>회원 탈퇴 시까지 (탈퇴 즉시 파기)</dd></div>
            <div><dt>거부 권리</dt><dd>동의를 거부할 수 있으나, 거부하면 회원 가입을 할 수 없습니다.</dd></div>
          </dl>
        </details>
      </fieldset>
      <p class="form-error" data-error role="alert" hidden></p>
      <button class="btn full" type="submit">가입하고 시작하기 ${icon("arrowRight", 16)}</button>
    </form>`,
    `이미 계정이 있나요? <a class="link" href="#/login?next=${encodeURIComponent(next)}">로그인</a>`,
  );
  const form = el.querySelector("form");
  function rules() {
    const pw = form.password.value;
    const r = {
      len: pw.length >= 8,
      alpha: /[A-Za-z]/.test(pw),
      digit: /\d/.test(pw),
      same: pw.length > 0 && pw === form.password2.value,
    };
    for (const [k, ok] of Object.entries(r)) el.querySelector(`[data-rule="${k}"]`).classList.toggle("ok", ok);
    return r;
  }
  form.addEventListener("input", rules);
  bindPasswordToggles(el);

  // ---- 약관 동의: "전체 동의" checks/unchecks all; it is checked only while every item is.
  const agreeAll = form.querySelector("[data-agree-all]");
  const agrees = [...form.querySelectorAll("[data-agree]")];
  form.addEventListener("change", (e) => {
    if (e.target === agreeAll) agrees.forEach((c) => (c.checked = agreeAll.checked));
    else if (e.target.matches("[data-agree]")) agreeAll.checked = agrees.every((c) => c.checked);
  });

  // ---- 중복 확인 (email / nickname)
  // confirmed[field] = the exact value the server said is available; editing the field clears it.
  const confirmed = { email: null, nickname: null };
  const normalize = { email: (v) => v.trim().toLowerCase(), nickname: (v) => v.trim() };

  function showHint(field, ok, msg) {
    const hint = el.querySelector(`[data-hint="${field}"]`);
    hint.className = `field-hint ${ok === true ? "ok" : ok === false ? "bad" : ""}`;
    hint.innerHTML = msg ? `${ok === true ? icon("check", 12) : ""} ${esc(msg)}` : "";
  }

  async function checkField(field) {
    const value = normalize[field](form[field].value);
    if (!value) {
      showHint(field, false, field === "email" ? "이메일을 입력해 주세요." : "닉네임을 입력해 주세요.");
      return false;
    }
    if (confirmed[field] === value) return true;
    const btn = el.querySelector(`[data-check="${field}"]`);
    btn.disabled = true;
    showHint(field, null, "확인 중…");
    try {
      const r = await api.get("/auth/availability", { [field]: value }, { auth: "none" });
      if (normalize[field](form[field].value) !== value) return false; // edited while we waited
      confirmed[field] = r.available ? value : null;
      showHint(field, r.available, r.message);
      return r.available;
    } catch (err) {
      showHint(field, false, err.message);
      return false;
    } finally {
      if (btn.isConnected) btn.disabled = false;
    }
  }

  el.addEventListener("click", (e) => {
    const b = e.target.closest("[data-check]");
    if (b) checkField(b.dataset.check);
  });
  for (const field of ["email", "nickname"]) {
    form[field].addEventListener("input", () => {
      if (confirmed[field] !== normalize[field](form[field].value)) {
        confirmed[field] = null;
        showHint(field, null, "");
      }
    });
    // Check automatically when leaving the field (only if something was typed).
    form[field].addEventListener("blur", (e) => {
      // Focus moving to a button (submit, 중복 확인, eye): don't insert a hint line now — it would push
      // that button down mid-click so the click misses. Submit and 중복 확인 run the check themselves.
      if (e.relatedTarget?.closest?.("button")) return;
      if (form[field].value.trim() && confirmed[field] !== normalize[field](form[field].value)) checkField(field);
    });
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = form.email.value.trim();
    const nickname = form.nickname.value.trim();
    const r = rules();
    let problem = "";
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) problem = "올바른 이메일을 입력해 주세요.";
    else if (nickname.length < 2 || nickname.length > 30) problem = "닉네임은 2~30자로 입력해 주세요.";
    else if (!NICK_RE.test(nickname)) problem = "닉네임은 한글, 영문, 숫자, _만 쓸 수 있어요.";
    else if (!r.len || !r.alpha || !r.digit) problem = "비밀번호는 8자 이상, 영문과 숫자를 모두 포함해야 해요.";
    else if (!r.same) problem = "비밀번호 확인이 일치하지 않아요.";
    else if (!form.over_14.checked) problem = "만 14세 이상만 가입할 수 있어요.";
    else if (!form.agree_terms.checked || !form.agree_privacy.checked) problem = "필수 약관에 모두 동의해 주세요.";
    if (problem) return setError(el, problem);
    const [emailOk, nickOk] = await Promise.all([checkField("email"), checkField("nickname")]);
    if (!emailOk || !nickOk) {
      setError(el, !emailOk ? "이메일 중복 확인을 통과하지 못했어요." : "닉네임 중복 확인을 통과하지 못했어요.");
      form[!emailOk ? "email" : "nickname"].focus();
      return;
    }
    const btn = form.querySelector('button[type="submit"]');
    btn.disabled = true;
    setError(el, "");
    try {
      await api.signup(email, form.password.value, nickname, {
        agree_terms: form.agree_terms.checked, agree_privacy: form.agree_privacy.checked, over_14: form.over_14.checked,
      });
      toast(`가입 완료! ${nickname}님, 환영해요.`, "success");
      navigate(next);
    } catch (err) {
      setError(el, err.message); // e.g. 409 "이미 사용 중인 이메일입니다."
    } finally {
      if (btn.isConnected) btn.disabled = false;
    }
  });
  setTimeout(() => form.email.focus());
  return { el };
}

// ================================================================== 아이디 찾기
export function renderFindId() {
  const el = shell(
    "아이디 찾기",
    "FIND YOUR ID",
    `<p class="muted auth-lead">가입할 때 정한 닉네임을 입력하면, 로그인 아이디(이메일)를 일부 가려서 보여드려요.</p>
    <form class="form-stack" novalidate>
      <label class="field"><span>닉네임</span><input name="nickname" autocomplete="nickname" required maxlength="30" placeholder="예: 그래픽카드장인"></label>
      <p class="form-error" data-error role="alert" hidden></p>
      <button class="btn full" type="submit">아이디 찾기 ${icon("arrowRight", 16)}</button>
    </form>
    <div data-result hidden></div>`,
    `<a class="link" href="#/login">로그인</a> · <a class="link" href="#/reset-password">비밀번호 찾기</a> · <a class="link" href="#/signup">회원가입</a>`,
  );
  const form = el.querySelector("form");
  const result = el.querySelector("[data-result]");
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const nickname = form.nickname.value.trim();
    if (!nickname) return setError(el, "닉네임을 입력해 주세요.");
    const btn = form.querySelector('button[type="submit"]');
    btn.disabled = true;
    setError(el, "");
    result.hidden = true;
    try {
      const r = await api.post("/auth/find-email", { nickname }, { auth: "none" });
      result.innerHTML = `
        <p class="auth-result"><span class="muted small">${esc(nickname)}님의 아이디(이메일)</span><strong data-masked>${esc(r.masked_email)}</strong></p>
        <div class="row-actions" style="margin-top:14px">
          <a class="btn full" href="#/login">로그인하러 가기</a>
          <a class="btn btn-secondary full" href="#/reset-password">비밀번호 찾기</a>
        </div>`;
      result.hidden = false;
    } catch (err) {
      setError(el, err.message); // 404: no such nickname, 429: too many tries
    } finally {
      if (btn.isConnected) btn.disabled = false;
    }
  });
  setTimeout(() => form.nickname.focus());
  return { el };
}

// ================================================================== 비밀번호 찾기
// Step 1: email -> a 6-digit code is mailed. Step 2: code + new password.
export function renderResetPassword() {
  const el = shell(
    "비밀번호 찾기",
    "RESET PASSWORD",
    `<p class="muted auth-lead" data-lead>가입한 이메일을 입력하면 비밀번호를 다시 정할 수 있는 <b>6자리 인증코드</b>를 보내드려요.</p>
    <form class="form-stack" data-step="email" novalidate>
      <label class="field"><span>이메일 (아이디)</span><input name="email" type="email" autocomplete="email" required maxlength="255" placeholder="you@example.com"></label>
      <p class="form-error" data-error role="alert" hidden></p>
      <button class="btn full" type="submit">인증코드 받기 ${icon("arrowRight", 16)}</button>
    </form>
    <form class="form-stack" data-step="code" novalidate hidden>
      <label class="field"><span>인증코드 <em class="muted">메일로 받은 6자리 숫자</em></span>
        <input name="code" class="code-input" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="000000" required></label>
      <div class="field"><label for="f-password">새 비밀번호 <em class="muted">8자 이상, 영문+숫자</em></label>${passwordInput("password", "new-password", 'required minlength="8" maxlength="128"')}</div>
      <div class="field"><label for="f-password2">새 비밀번호 확인</label>${passwordInput("password2", "new-password", "required")}</div>
      <ul class="pw-rules" data-rules>
        <li data-rule="len">8자 이상</li><li data-rule="alpha">영문 포함</li><li data-rule="digit">숫자 포함</li><li data-rule="same">확인과 일치</li>
      </ul>
      <p class="form-error" data-error-code role="alert" hidden></p>
      <button class="btn full" type="submit">비밀번호 바꾸기 ${icon("arrowRight", 16)}</button>
      <p class="muted small" style="text-align:center;margin:0">메일이 안 왔나요? 스팸함을 확인하거나 <button type="button" class="link-button small" data-resend>인증코드 다시 받기</button></p>
    </form>`,
    `<a class="link" href="#/login">로그인</a> · <a class="link" href="#/find-id">아이디 찾기</a>`,
  );
  const emailForm = el.querySelector('[data-step="email"]');
  const codeForm = el.querySelector('[data-step="code"]');
  const lead = el.querySelector("[data-lead]");
  let email = "";

  const codeError = (msg) => {
    const box = el.querySelector("[data-error-code]");
    box.textContent = msg || "";
    box.hidden = !msg;
  };

  async function sendCode(btn) {
    btn.disabled = true;
    try {
      await api.post("/auth/password-reset/request", { email }, { auth: "none" });
    } finally {
      if (btn.isConnected) btn.disabled = false;
    }
  }

  emailForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    email = emailForm.email.value.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return setError(el, "올바른 이메일을 입력해 주세요.");
    setError(el, "");
    try {
      await sendCode(emailForm.querySelector('button[type="submit"]'));
      // Same text whether or not the address is registered (the server doesn't tell us either).
      lead.innerHTML = `<b>${esc(email)}</b>이(가) 가입된 이메일이라면 인증코드를 보냈어요. 메일함(스팸함 포함)을 확인해 주세요. 코드는 10분 동안 쓸 수 있어요.`;
      emailForm.hidden = true;
      codeForm.hidden = false;
      codeForm.code.focus();
    } catch (err) {
      setError(el, err.message); // 429: cooldown / too many requests, 503: mail not available
    }
  });

  function rules() {
    const pw = codeForm.password.value;
    const r = {
      len: pw.length >= 8,
      alpha: /[A-Za-z]/.test(pw),
      digit: /\d/.test(pw),
      same: pw.length > 0 && pw === codeForm.password2.value,
    };
    for (const [k, ok] of Object.entries(r)) el.querySelector(`[data-rule="${k}"]`).classList.toggle("ok", ok);
    return r;
  }
  codeForm.addEventListener("input", (e) => {
    if (e.target === codeForm.code) codeForm.code.value = codeForm.code.value.replace(/\D/g, "").slice(0, 6);
    rules();
  });
  bindPasswordToggles(codeForm, codeForm);

  el.querySelector("[data-resend]").addEventListener("click", async (e) => {
    codeError("");
    try {
      await sendCode(e.currentTarget);
      toast("인증코드를 다시 보냈어요. 이전 코드는 더 이상 쓸 수 없어요.", "success");
      codeForm.code.value = "";
      codeForm.code.focus();
    } catch (err) {
      codeError(err.message);
    }
  });

  codeForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const code = codeForm.code.value.trim();
    const r = rules();
    let problem = "";
    if (!/^\d{6}$/.test(code)) problem = "메일로 받은 6자리 인증코드를 입력해 주세요.";
    else if (!r.len || !r.alpha || !r.digit) problem = "비밀번호는 8자 이상, 영문과 숫자를 모두 포함해야 해요.";
    else if (!r.same) problem = "비밀번호 확인이 일치하지 않아요.";
    if (problem) return codeError(problem);
    const btn = codeForm.querySelector('button[type="submit"]');
    btn.disabled = true;
    codeError("");
    try {
      await api.post("/auth/password-reset/confirm", { email, code, new_password: codeForm.password.value }, { auth: "none" });
      if (api.isLoggedIn()) api.forgetSession(); // every session was revoked by the reset
      toast("비밀번호를 바꿨어요. 새 비밀번호로 로그인해 주세요.", "success", 5000);
      navigate("/login");
    } catch (err) {
      codeError(err.message); // wrong / expired code (with tries left), or password rule
      if (/다시 받아/.test(err.message)) codeForm.code.value = "";
    } finally {
      if (btn.isConnected) btn.disabled = false;
    }
  });
  setTimeout(() => emailForm.email.focus());
  return { el };
}

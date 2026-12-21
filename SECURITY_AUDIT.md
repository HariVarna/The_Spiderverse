# ARACHNOS / SPIDEY — Security Audit

**Audit Date:** 2026-12-21  
**Scope:** Authentication, authorization, API surface, secrets management, command execution, input validation, and frontend security.  
**Note:** No live secrets were read or exposed during this audit.

---

## Risk Classification

- **Confirmed Vulnerability:** Verified directly in source code as exploitable under default or normal configuration.
- **Potential Risk:** Conditional vulnerability depending on deployment topology, future endpoint exposure, or misconfiguration.

---

## 1. Confirmed Vulnerabilities

### SEC-01: Unauthenticated Desktop Screen Capture Endpoint
- **Severity:** **Critical**
- **Status:** Confirmed Vulnerability
- **Location:** `core/agent.py` — `api_screenshot_vision` (`GET /api/vision/screenshot`, lines 347–350)
- **Current Implementation:**
  ```python
  @agent_router.get("/vision/screenshot")
  async def api_screenshot_vision():
      from modules.vision import capture_screen_bytes
      return Response(content=capture_screen_bytes(), media_type="image/jpeg")
  ```
- **Problem:** No `Depends(require_auth)` dependency. Combined with `HOST=0.0.0.0` (default in `.env.example` and `core/config.py`), any device on the local network (or internet if deployed/port-forwarded) can continuously capture the owner's live desktop screen without authentication.
- **Impact:** Complete compromise of desktop visual privacy (passwords, messages, documents, terminals).
- **Remediation:** Add `auth_user = Depends(require_auth)` to `/api/vision/screenshot` and update `ui/app.js` `toggleScreenPresent()` to fetch via `authFetch` (Blob URL) instead of an unauthenticated `<img src>` URL.

### SEC-02: Hardcoded Default Password & JWT Signing Key
- **Severity:** **Critical**
- **Status:** Confirmed Vulnerability
- **Location:** `core/config.py` — `Settings.WEB_PASSWORD` & `Settings.SECRET_KEY` (lines 29–30)
- **Current Implementation:**
  ```python
  WEB_PASSWORD = os.getenv("WEB_PASSWORD", "spidey123")
  SECRET_KEY = os.getenv("SECRET_KEY", "arachnos-super-secret-key-2026")
  ```
- **Problem:** `.env.example` does not even list `WEB_PASSWORD` or `SECRET_KEY`. Any user who copies `.env.example` to `.env` runs with the publicly known password `spidey123` and publicly known JWT secret `arachnos-super-secret-key-2026`.
- **Impact:** Full authentication bypass (attacker can log in with `spidey123` or mint valid admin JWTs offline).
- **Remediation:**
  1. Generate a random `SECRET_KEY` automatically on first run (persisted to `data/.secret_key` or `.env`) if unset.
  2. Require explicit `WEB_PASSWORD` configuration or bind to `127.0.0.1` by default when `WEB_PASSWORD` is not set.
  3. Add `WEB_PASSWORD` and `SECRET_KEY` to `.env.example`.

### SEC-03: Unauthenticated State-Mutating & Information Endpoints
- **Severity:** **High**
- **Status:** Confirmed Vulnerability
- **Location:** `core/agent.py`
  - `GET /api/status` (line 225)
  - `GET /api/tasks` (line 458)
  - `DELETE /api/history` (line 467)
  - `POST /api/voice/mute` (line 410)
  - `POST /api/voice/unmute` (line 415)
  - `POST /api/wake/trigger` (line 373)
  - `GET /api/wake/status` (line 382)
- **Problem:** None of these routes enforce `Depends(require_auth)`.
- **Impact:** Unauthenticated users on the network can wipe conversation history, mute/unmute TTS, trigger voice greetings, and read task results/descriptions.
- **Remediation:** Require `Depends(require_auth)` on all endpoints except `/health`, `/api/auth/login`, and minimal unauthenticated auth-probe metadata (`/api/auth/config` returning only `{"requires_auth": bool}`).

### SEC-04: Stored / Reflected Cross-Site Scripting (XSS) in Web UI
- **Severity:** **High**
- **Status:** Confirmed Vulnerability
- **Location:** `ui/app.js`
  - `renderFormattedText()` (lines 85–107): inserts `marked.parse(text)` directly into `innerHTML` without sanitization.
  - `loadMemory()` (lines 250–266): interpolates `profile[k].value`, `f.category`, `f.fact`, `f.timestamp` into `innerHTML`.
  - `loadTasks()` (lines 285–290): interpolates `t.id`, `t.status`, `t.description`, `t.result` into `innerHTML`.
- **Problem:** Untrusted content from Tavily web search results, Notion pages, Telegram messages, or LLM outputs is rendered as raw HTML.
- **Impact:** Arbitrary JavaScript execution in the authenticated Web UI (e.g., exfiltrating `authToken` or calling `/api/settings` to read/overwrite configuration).
- **Remediation:** Sanitize all `marked.parse()` output with DOMPurify (`DOMPurify.sanitize(...)`) and escape all dynamic text in `loadMemory()` and `loadTasks()` using `escapeHtml()` or `textContent`.

### SEC-05: JWT Accepted in URL Query Parameters
- **Severity:** **High**
- **Status:** Confirmed Vulnerability
- **Location:** `core/auth.py` — `get_current_token` (lines 82–83)
- **Current Implementation:** `elif "access_token" in request.query_params: token = request.query_params["access_token"]`
- **Problem:** Tokens in query strings leak into Uvicorn access logs, browser history, `Referer` headers, and reverse proxy logs.
- **Impact:** Token disclosure and session hijacking.
- **Remediation:** Remove query-parameter token extraction; accept `Authorization: Bearer <token>` header (or `HttpOnly; SameSite=Strict` cookie) only.

### SEC-06: Wildcard CORS Policy
- **Severity:** **Medium**
- **Status:** Confirmed Vulnerability
- **Location:** `main.py` (lines 18–23)
- **Current Implementation:** `allow_origins=["*"]`, `allow_methods=["*"]`, `allow_headers=["*"]`.
- **Problem:** Permits any website visited by the user to make cross-origin requests to `http://localhost:8747`.
- **Impact:** Combined with unauthenticated endpoints (`DELETE /api/history`, `/api/vision/screenshot`), any malicious webpage can interact with the local server.
- **Remediation:** Restrict `allow_origins` to explicit configured origins (defaulting to `["http://localhost:8747", "http://127.0.0.1:8747"]`).

### SEC-07: No Brute-Force Protection on Login
- **Severity:** **Medium**
- **Status:** Confirmed Vulnerability
- **Location:** `core/agent.py` — `login` (`POST /api/auth/login`, lines 214–219)
- **Problem:** Unlimited password attempts with no rate limiting, lockout, or exponential backoff.
- **Impact:** `WEB_PASSWORD` can be brute-forced rapidly over LAN or localhost.
- **Remediation:** Add per-IP sliding-window rate limiting (e.g., max 5 failed attempts per minute, then temporary lockout).

---

## 2. Potential Risks & Hardening Gaps

### SEC-08: Subprocess & Shell Interpolation Risks
- **Severity:** **Medium** (Potential Risk)
- **Locations:**
  - `core/voice.py:_speak_espeak` (line 141): `ps_script = f"... $synth.Speak('{safe_text}')"` passed to `powershell -Command`.
  - `modules/automation.py:type_text` (line 23): `ps_cmd = f"... $wsh.SendKeys('{safe_text}')"` passed to `powershell -c`.
  - `modules/apps.py:open_app` (line 154): `subprocess.Popen(cmd, shell=True)` on Windows.
- **Problem:** String interpolation into PowerShell `-Command` or `shell=True` is fragile; LLM-generated text passed to `type_text` or `speak` could trigger unintended PowerShell/SendKeys behavior if escaping is incomplete.
- **Remediation:** Avoid `shell=True`; pass text to PowerShell via `stdin` (`[Console]::In.ReadToEnd()`) or environment variables instead of command-line string interpolation.

### SEC-09: Telegram Authorization Guard Logic
- **Severity:** **Medium** (Potential Risk)
- **Location:** `modules/telegram_bot.py` (line 199)
- **Current Implementation:** `if ALLOWED_ID and user_id != ALLOWED_ID:`
- **Problem:** Currently mitigated at startup by `if not ALLOWED_ID: return` in `start_telegram_bot()`, but if `_poll_loop()` is ever invoked when `ALLOWED_ID == 0`, the `if ALLOWED_ID and ...` condition evaluates to `False` and allows **all** Telegram users.
- **Remediation:** Invert to fail-closed: `if not ALLOWED_ID or user_id != ALLOWED_ID:`.

### SEC-10: Unchecked `folder` Parameter in `modules/files.py`
- **Severity:** **Medium** (Potential Risk)
- **Location:** `modules/files.py` — `search_files(query, folder=None)` (line 30)
- **Problem:** When `folder` is supplied, `_is_allowed(Path(folder))` is never called.
- **Remediation:** Validate `folder` against `_is_allowed()` before searching.

### SEC-11: External CDN Scripts Without Subresource Integrity (SRI)
- **Severity:** **Low**
- **Location:** `ui/index.html` (lines 11–13)
- **Problem:** Loads `marked.min.js`, `highlight.min.js`, `dompurify.min.js`, and `atom-one-dark.min.css` from `cdn.jsdelivr.net` without `integrity` attributes.
- **Remediation:** Pin exact versions with SRI `integrity="..."` hashes or vendor assets locally under `ui/vendor/` (planned for Phase 4 / offline bundle).

---

## 3. Phase 1 Remediation Status & Verification

**Verification Command:** `.\.venv\Scripts\python.exe -m pytest -v tests/test_security.py`  
**Result:** **37 passed** (exit code `0`)

| ID | Finding | Status | Verification Evidence |
|---|---|---|---|
| SEC-01 | Unauthenticated `/api/vision/screenshot` & screen privacy | **Fixed** | `test_screen_capture_requires_auth_and_consent`, `test_protected_endpoints_reject_unauthenticated` |
| SEC-02 | Hardcoded `WEB_PASSWORD` (`spidey123`) & `SECRET_KEY` | **Fixed** | `test_missing_production_and_lan_secrets_fail_closed` |
| SEC-03 | Unauthenticated `/api/status`, `/api/tasks`, `/api/history`, `/api/voice/*`, `/api/wake/*` | **Fixed** | `test_protected_endpoints_reject_unauthenticated` (27 route cases) |
| SEC-04 | Stored/Reflected XSS in `ui/app.js` | **Fixed** | `test_frontend_xss_sanitization_present` (DOMPurify + `escapeHtml` + URI allowlist) |
| SEC-05 | JWT in URL query parameter (`?access_token=`) | **Fixed** | `test_expired_invalid_and_revoked_tokens` |
| SEC-06 | Wildcard CORS (`*`) & missing `TrustedHostMiddleware` | **Fixed** | `test_cors_blocks_untrusted_origin_and_allows_local` |
| SEC-07 | No brute-force protection on `/api/auth/login` | **Fixed** | `test_login_brute_force_rate_limit` (`429` + `Retry-After`) |
| SEC-08 | PowerShell / `SendKeys` / `shell=True` command risks | **Fixed** | `test_dangerous_automation_requires_confirmation_and_escapes`, `test_automation_endpoint_requires_confirm` |
| SEC-09 | Telegram `ALLOWED_ID` fail-open edge case | **Fixed** | `modules/telegram_bot.py` (`if not ALLOWED_ID or user_id != ALLOWED_ID`) |
| SEC-10 | Unchecked `folder` in `search_files` & path traversal oracle | **Fixed** | `test_path_traversal_and_url_validation` |
| SEC-11 | External CDN scripts without SRI hashes | **Remaining (Low)** | Deferred to local asset bundling / Phase 4 |

### Remaining Risks & Operational Notes
- **Local `.env` migration:** Because `HOST` now defaults to `127.0.0.1` and LAN/production mode fails closed without an explicit `WEB_PASSWORD`, existing `.env` files that still have `HOST=0.0.0.0` without `WEB_PASSWORD` will intentionally refuse to start until either `HOST=127.0.0.1` is set or a strong `WEB_PASSWORD` is configured.
- **In-memory revocation/rate-limit stores:** `_REVOKED_JTIS` and `_FAILED_LOGINS` in `core/auth.py` reset on server restart (acceptable for single-node local deployment; if multi-worker deployment is introduced, move to shared storage).
- **External CDN scripts (`SEC-11`):** `marked`, `highlight.js`, and `DOMPurify` are loaded from `cdn.jsdelivr.net` without SRI hashes; local vendoring is recommended for strict offline/air-gapped security.

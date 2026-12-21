"""
SPIDEY — Authentication & Security System
PyJWT HS256 Authentication, Claim Validation, Token Revocation & Brute-Force Protection
"""

import hmac
import threading
import time
import uuid
from typing import Optional

import jwt
from fastapi import Request, HTTPException, Security, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from core.config import settings

security = HTTPBearer(auto_error=False)

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "arachnos"
JWT_AUDIENCE = "arachnos-ui"

_LOCK = threading.Lock()
_REVOKED_JTIS: dict[str, int] = {}
_FAILED_LOGINS: dict[str, list[float]] = {}

MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 60


def _prune_revoked(now: int) -> None:
    expired = [jti for jti, exp in _REVOKED_JTIS.items() if exp < now]
    for jti in expired:
        _REVOKED_JTIS.pop(jti, None)


def create_access_token(payload: dict, expires_in_seconds: Optional[int] = None) -> str:
    """Create a signed JWT token with standard security claims."""
    ttl = expires_in_seconds if expires_in_seconds is not None else settings.SESSION_TTL_SECONDS
    now = int(time.time())
    token_payload = {
        **payload,
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(token_payload, settings.SECRET_KEY, algorithm=JWT_ALGORITHM)


def verify_token(token: str) -> Optional[dict]:
    """Verify JWT signature, expiration, issuer, audience, and revocation status."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["exp", "iat", "iss", "aud", "jti", "sub"]},
        )
        jti = payload.get("jti")
        now = int(time.time())
        with _LOCK:
            _prune_revoked(now)
            if jti in _REVOKED_JTIS:
                return None
        return payload
    except jwt.PyJWTError:
        return None


def revoke_token(token: str) -> bool:
    """Revoke an active JWT token until its expiration."""
    payload = verify_token(token)
    if not payload:
        return False
    jti = payload.get("jti")
    exp = int(payload.get("exp", int(time.time())))
    if jti:
        with _LOCK:
            _REVOKED_JTIS[jti] = exp
        return True
    return False


def verify_password(provided_password: str) -> bool:
    """Verify provided password against configured WEB_PASSWORD using constant-time comparison."""
    if not settings.WEB_PASSWORD or not provided_password:
        return False
    return hmac.compare_digest(provided_password, settings.WEB_PASSWORD)


def check_login_rate_limit(client_ip: str) -> None:
    """Enforce per-IP brute-force protection on login attempts."""
    now = time.time()
    cutoff = now - LOGIN_WINDOW_SECONDS
    with _LOCK:
        attempts = [t for t in _FAILED_LOGINS.get(client_ip, []) if t > cutoff]
        _FAILED_LOGINS[client_ip] = attempts
        if len(attempts) >= MAX_LOGIN_ATTEMPTS:
            retry_after = max(1, int(LOGIN_WINDOW_SECONDS - (now - attempts[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )


def record_failed_login(client_ip: str) -> None:
    now = time.time()
    cutoff = now - LOGIN_WINDOW_SECONDS
    with _LOCK:
        attempts = [t for t in _FAILED_LOGINS.get(client_ip, []) if t > cutoff]
        attempts.append(now)
        _FAILED_LOGINS[client_ip] = attempts


def clear_failed_logins(client_ip: str) -> None:
    with _LOCK:
        _FAILED_LOGINS.pop(client_ip, None)


def extract_bearer_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = None,
) -> Optional[str]:
    """Extract Bearer token from Authorization header only (never from URL query params)."""
    if credentials and credentials.credentials:
        return credentials.credentials
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    return None


async def get_current_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
) -> Optional[dict]:
    """Extract and verify JWT from Authorization header."""
    token = extract_bearer_token(request, credentials)
    if not token:
        return None
    return verify_token(token)


async def require_auth(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
) -> dict:
    """Dependency enforcing valid authentication on protected endpoints."""
    if not settings.WEB_PASSWORD or not settings.SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server authentication is not properly configured.",
        )

    payload = await get_current_token(request, credentials)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or revoked access token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload

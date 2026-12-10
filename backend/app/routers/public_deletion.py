from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import FileResponse
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.security import (
    DELETION_TOKEN_EXPIRE_MINUTES,
    create_deletion_token,
    decode_deletion_token,
    generate_session_token,
    verify_password,
)
from app.db.session import get_db
from app.models import AccountDeletionAudit, AccountDeletionChallenge, User
from app.schemas.public_deletion import (
    PublicAccountDeletionAuthorizeRequest,
    PublicAccountDeletionAuthorizeResponse,
    PublicAccountDeletionConfirmRequest,
    PublicAccountDeletionConfirmResponse,
)
from app.services.account_deletion_service import delete_or_anonymize_user
from app.services.rate_limit_service import (
    enforce_rate_limit,
    extract_client_ip,
)

router = APIRouter(tags=["public-account-deletion"])

_TIMING_SAFE_DUMMY_HASH = "$2b$12$e868d44747792ecf69d3eO1l69V4v13nBvR6c.g6U8l5K4D.nL5ea"
_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
_STATIC_HTML_PATH = _STATIC_DIR / "account_deletion.html"
_STATIC_CSS_PATH = _STATIC_DIR / "account_deletion.css"
_STATIC_JS_PATH = _STATIC_DIR / "account_deletion.js"

_RATE_WINDOW_SECONDS = 15 * 60
_MAX_AUTH_PER_IP = 10
_MAX_AUTH_PER_MOBILE = 10
_MAX_CONFIRM_PER_IP = 10

_NO_STORE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate",
    "Pragma": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


@router.get(
    "/account-deletion",
    include_in_schema=False,
)
def serve_account_deletion_page() -> FileResponse:
    """Serve the public external account-deletion page with strict CSP."""
    headers = {
        **_NO_STORE_HEADERS,
        "Content-Security-Policy": (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' data:; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'"
        ),
    }
    return FileResponse(
        path=_STATIC_HTML_PATH,
        media_type="text/html; charset=utf-8",
        headers=headers,
    )


@router.get(
    "/static/account_deletion.css",
    include_in_schema=False,
)
def serve_account_deletion_css() -> FileResponse:
    """Serve same-origin CSS for the account-deletion page."""
    return FileResponse(
        path=_STATIC_CSS_PATH,
        media_type="text/css; charset=utf-8",
        headers=_NO_STORE_HEADERS,
    )


@router.get(
    "/static/account_deletion.js",
    include_in_schema=False,
)
def serve_account_deletion_js() -> FileResponse:
    """Serve same-origin JavaScript for the account-deletion page."""
    return FileResponse(
        path=_STATIC_JS_PATH,
        media_type="application/javascript; charset=utf-8",
        headers=_NO_STORE_HEADERS,
    )


@router.post(
    "/api/v1/public/account-deletion/authorize",
    response_model=PublicAccountDeletionAuthorizeResponse,
    status_code=status.HTTP_200_OK,
)
def authorize_public_account_deletion(
    payload: PublicAccountDeletionAuthorizeRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicAccountDeletionAuthorizeResponse:
    """Verify customer credentials without altering their active app session
    and issue a short-lived, single-use, purpose-limited deletion token.

    Note: Both successful and failed authorization attempts consume the per-mobile
    attempt allowance (10 requests per 15 minutes) atomically before password verification.
    """
    for k, v in _NO_STORE_HEADERS.items():
        response.headers[k] = v

    client_ip = extract_client_ip(request)
    enforce_rate_limit(
        db,
        scope="deletion_auth_ip",
        raw_identifier=client_ip,
        max_attempts=_MAX_AUTH_PER_IP,
        window_seconds=_RATE_WINDOW_SECONDS,
    )

    cleaned_mobile = payload.mobile.strip()
    enforce_rate_limit(
        db,
        scope="deletion_auth_mobile",
        raw_identifier=cleaned_mobile,
        max_attempts=_MAX_AUTH_PER_MOBILE,
        window_seconds=_RATE_WINDOW_SECONDS,
    )

    user = db.scalars(select(User).where(User.mobile == cleaned_mobile)).first()
    if user is None or user.is_anonymized:
        verify_password(payload.password, _TIMING_SAFE_DUMMY_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid mobile number or password",
            headers=_NO_STORE_HEADERS,
        )

    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid mobile number or password",
            headers=_NO_STORE_HEADERS,
        )

    if not user.is_active or user.role != "customer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid mobile number or password",
            headers=_NO_STORE_HEADERS,
        )

    now_utc = datetime.now(timezone.utc)
    expires_delta = timedelta(minutes=DELETION_TOKEN_EXPIRE_MINUTES)
    expires_at = now_utc + expires_delta
    jti = generate_session_token()

    # Invalidate any previous unused challenges for this user and prune stale rows.
    db.execute(
        delete(AccountDeletionChallenge).where(
            AccountDeletionChallenge.user_id == user.id,
            AccountDeletionChallenge.used_at.is_(None),
        )
    )
    db.execute(
        delete(AccountDeletionChallenge).where(
            AccountDeletionChallenge.expires_at < now_utc - timedelta(hours=24)
        )
    )

    challenge = AccountDeletionChallenge(
        jti=jti,
        user_id=user.id,
        expires_at=expires_at,
    )
    db.add(challenge)
    db.commit()

    deletion_token = create_deletion_token(
        subject=str(user.id),
        jti=jti,
        expires_delta=expires_delta,
    )

    return PublicAccountDeletionAuthorizeResponse(
        deletion_token=deletion_token,
        expires_in=int(expires_delta.total_seconds()),
        message="Identity verified. Please confirm permanent account deletion.",
    )


def _extract_deletion_token(
    payload_token: str | None,
    authorization: str | None,
) -> str:
    if authorization and authorization.strip():
        parts = authorization.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
    if payload_token and payload_token.strip():
        return payload_token.strip()
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Deletion authorization token is required",
        headers=_NO_STORE_HEADERS,
    )


@router.post(
    "/api/v1/public/account-deletion/confirm",
    response_model=PublicAccountDeletionConfirmResponse,
    status_code=status.HTTP_200_OK,
)
def confirm_public_account_deletion(
    payload: PublicAccountDeletionConfirmRequest,
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> PublicAccountDeletionConfirmResponse:
    """Validate and atomically consume the deletion challenge, then delete/anonymize."""
    for k, v in _NO_STORE_HEADERS.items():
        response.headers[k] = v

    client_ip = extract_client_ip(request)
    enforce_rate_limit(
        db,
        scope="deletion_confirm_ip",
        raw_identifier=client_ip,
        max_attempts=_MAX_CONFIRM_PER_IP,
        window_seconds=_RATE_WINDOW_SECONDS,
    )

    if not payload.acknowledged:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit acknowledgement is required to delete your account.",
            headers=_NO_STORE_HEADERS,
        )

    raw_token = _extract_deletion_token(payload.deletion_token, authorization)

    try:
        claims = decode_deletion_token(raw_token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Deletion authorization has expired",
            headers=_NO_STORE_HEADERS,
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid deletion authorization token",
            headers=_NO_STORE_HEADERS,
        )

    try:
        user_id = int(claims["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid deletion authorization token",
            headers=_NO_STORE_HEADERS,
        )

    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid deletion authorization token",
            headers=_NO_STORE_HEADERS,
        )

    now_utc = datetime.now(timezone.utc)

    try:
        # Atomically consume the challenge only if unused and unexpired.
        consume_result = db.execute(
            update(AccountDeletionChallenge)
            .where(
                AccountDeletionChallenge.jti == jti,
                AccountDeletionChallenge.user_id == user_id,
                AccountDeletionChallenge.used_at.is_(None),
                AccountDeletionChallenge.expires_at > now_utc,
            )
            .values(used_at=now_utc)
        )
        if consume_result.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Deletion authorization is invalid or has already been used",
                headers=_NO_STORE_HEADERS,
            )

        target_user = db.get(User, user_id)
        if target_user is None or target_user.role != "customer":
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Deletion authorization is invalid",
                headers=_NO_STORE_HEADERS,
            )

        if target_user.is_anonymized:
            db.execute(
                delete(AccountDeletionChallenge).where(
                    AccountDeletionChallenge.user_id == user_id,
                    AccountDeletionChallenge.used_at.is_(None),
                )
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Account has already been deleted and anonymized.",
                headers=_NO_STORE_HEADERS,
            )

        result = delete_or_anonymize_user(
            db,
            user_id=user_id,
            actor_id=user_id,
            commit=False,
        )

        db.add(
            AccountDeletionAudit(
                deleted_user_id=user_id,
                role="customer",
                source="external_web",
                action=result.action,
            )
        )
        db.commit()
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise

    return PublicAccountDeletionConfirmResponse(
        action=result.action,
        message=(
            "Your account has been permanently deleted."
            if result.action == "deleted"
            else "Your account has been deleted and associated historical records have been anonymized."
        ),
    )

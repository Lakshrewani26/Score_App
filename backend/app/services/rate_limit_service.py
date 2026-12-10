from __future__ import annotations

import ipaddress
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, status
from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hmac_identifier
from app.models import PublicRateLimit


def extract_client_ip(request: Request) -> str:
    """Extract client IP safely behind a single trusted reverse proxy (Railway).

    When X-Forwarded-For is present, uses the rightmost valid IP address appended
    by the edge proxy so clients cannot spoof earlier header entries.
    """
    xff = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if xff:
        parts = [part.strip() for part in xff.split(",") if part.strip()]
        for candidate in reversed(parts):
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                continue

    if request.client and request.client.host:
        return request.client.host

    return "unknown"


def cleanup_expired_rate_limits(
    db: Session,
    *,
    older_than_hours: int = 24,
    now_utc: datetime | None = None,
) -> int:
    """Delete expired PublicRateLimit rows older than `older_than_hours`.

    Runs in its own isolated session so cleanup never interferes with caller
    transactions and active rate-limit windows remain untouched.
    """
    ref_time = now_utc or datetime.now(timezone.utc)
    cutoff = ref_time - timedelta(hours=older_than_hours)

    with Session(
        bind=db.get_bind(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    ) as cleanup_db:
        res = cleanup_db.execute(
            delete(PublicRateLimit).where(PublicRateLimit.window_start < cutoff)
        )
        cleanup_db.commit()
        return int(res.rowcount or 0)


def _increment_rate_limit(
    db: Session,
    *,
    scope: str,
    identifier_hash: str,
    window_seconds: int,
    now_utc: datetime,
) -> int:
    """Atomically increment or reset a fixed-window rate-limit counter in its own session."""
    cutoff = now_utc - timedelta(seconds=window_seconds)

    with Session(
        bind=db.get_bind(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    ) as rl_db:
        dialect_name = rl_db.get_bind().dialect.name
        if dialect_name == "postgresql":
            table = PublicRateLimit.__table__
            stmt = (
                pg_insert(PublicRateLimit)
                .values(
                    scope=scope,
                    identifier_hash=identifier_hash,
                    window_start=now_utc,
                    attempts=1,
                )
                .on_conflict_do_update(
                    constraint="uq_public_rate_limits_scope_identifier",
                    set_={
                        "attempts": case(
                            (table.c.window_start <= cutoff, 1),
                            else_=table.c.attempts + 1,
                        ),
                        "window_start": case(
                            (table.c.window_start <= cutoff, now_utc),
                            else_=table.c.window_start,
                        ),
                        "updated_at": now_utc,
                    },
                )
                .returning(PublicRateLimit.attempts)
            )
            attempts = rl_db.scalar(stmt) or 1
            rl_db.commit()
            return int(attempts)

        if dialect_name == "sqlite":
            table = PublicRateLimit.__table__
            stmt = (
                sqlite_insert(PublicRateLimit)
                .values(
                    scope=scope,
                    identifier_hash=identifier_hash,
                    window_start=now_utc,
                    attempts=1,
                )
                .on_conflict_do_update(
                    index_elements=["scope", "identifier_hash"],
                    set_={
                        "attempts": case(
                            (table.c.window_start <= cutoff, 1),
                            else_=table.c.attempts + 1,
                        ),
                        "window_start": case(
                            (table.c.window_start <= cutoff, now_utc),
                            else_=table.c.window_start,
                        ),
                        "updated_at": now_utc,
                    },
                )
                .returning(PublicRateLimit.attempts)
            )
            attempts = rl_db.scalar(stmt) or 1
            rl_db.commit()
            return int(attempts)

        # Generic fallback with retry on concurrent initial insert
        for _ in range(3):
            record = rl_db.scalar(
                select(PublicRateLimit).where(
                    PublicRateLimit.scope == scope,
                    PublicRateLimit.identifier_hash == identifier_hash,
                )
            )
            if record is None:
                try:
                    record = PublicRateLimit(
                        scope=scope,
                        identifier_hash=identifier_hash,
                        window_start=now_utc,
                        attempts=1,
                    )
                    rl_db.add(record)
                    rl_db.commit()
                    return 1
                except IntegrityError:
                    rl_db.rollback()
                    continue

            record_window = record.window_start
            if record_window.tzinfo is None:
                record_window = record_window.replace(tzinfo=timezone.utc)

            if record_window <= cutoff:
                record.window_start = now_utc
                record.attempts = 1
            else:
                record.attempts += 1

            rl_db.commit()
            return int(record.attempts)

        raise RuntimeError("Failed to update rate-limit counter due to contention")


def enforce_rate_limit(
    db: Session,
    *,
    scope: str,
    raw_identifier: str,
    max_attempts: int,
    window_seconds: int,
) -> None:
    """Atomically increment counter for hashed identifier and raise HTTP 429 if exceeded."""
    now_utc = datetime.now(timezone.utc)
    ident_hash = hmac_identifier(f"{scope}:{raw_identifier}")
    attempts = _increment_rate_limit(
        db,
        scope=scope,
        identifier_hash=ident_hash,
        window_seconds=window_seconds,
        now_utc=now_utc,
    )

    # Opportunistic cleanup (~5% of requests) to avoid full-table scans on every request.
    if secrets.randbelow(20) == 0:
        cleanup_expired_rate_limits(db, older_than_hours=24, now_utc=now_utc)

    if attempts > max_attempts:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Cache-Control": "no-store"},
        )

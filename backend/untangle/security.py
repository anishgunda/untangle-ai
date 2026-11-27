import asyncio
import hashlib
import hmac
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import jwt
from fastapi import Request
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .db import rate_sessions
from .errors import ApiError, unauthorized
from .models import ClerkIdentityEvent, RateLimitBucket, User, UserSettings, WebhookReceipt, Workspace

DEMO_COOKIE = "untangle-demo"
DEMO_SECONDS = 8 * 60 * 60
USER_ID = re.compile(r"user_[A-Za-z0-9_]{1,123}\Z")
SESSION_ID = re.compile(r"sess_[A-Za-z0-9_]{1,123}\Z")
COOKIE_PATTERN = re.compile(r"([a-f0-9-]{36})\.([0-9]{13})\.([a-f0-9]{64})\Z")


@dataclass(frozen=True)
class Owner:
    id: UUID
    mode: Literal["account", "demo"]


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def iso(value: datetime | None) -> str | None:
    return value.replace(tzinfo=UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z") if value else None


def same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site" or (origin and origin not in settings().origins):
        raise ApiError(403, "invalid_origin", "This request must come from the application.")


def sign_demo(identifier: UUID, expiry: datetime) -> str:
    secret = settings().demo_session_secret
    if len(secret) < 32:
        raise ApiError(503, "unavailable", "Interactive demo is unavailable.")
    milliseconds = (expiry - datetime(1970, 1, 1)) // timedelta(milliseconds=1)
    payload = f"{identifier}.{milliseconds}"
    return payload + "." + hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def demo_identity(value: str | None) -> tuple[UUID, datetime] | None:
    match = COOKIE_PATTERN.fullmatch(value or "")
    if not match or len(settings().demo_session_secret) < 32:
        return None
    identifier, timestamp, _signature = match.groups()
    try:
        session_id = UUID(identifier)
    except ValueError:
        return None
    expiry = datetime.fromtimestamp(int(timestamp) / 1000, tz=UTC).replace(tzinfo=None)
    return (session_id, expiry) if expiry > now() and hmac.compare_digest(value, sign_demo(session_id, expiry)) else None


@lru_cache
def jwks(issuer: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(issuer + "/.well-known/jwks.json", lifespan=300, timeout=5)


def decode_session(token: str) -> str:
    config = settings()
    issuer = config.clerk_issuer.rstrip("/")
    parts = urlsplit(issuer)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or len(token) > 8192:
        raise unauthorized()
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256":
            raise unauthorized()
        if config.clerk_jwt_key:
            key = config.clerk_jwt_key.replace("\\n", "\n")
        else:
            keys = jwks(issuer).get_signing_keys()
            key = next((key.key for key in keys if key.key_id == header.get("kid")), None)
            if key is None:
                raise unauthorized()
        claims = jwt.decode(token, key, algorithms=["RS256"], issuer=issuer,
                            audience=config.clerk_audience or None, leeway=5,
                            options={"require": ["sub", "sid", "iss", "exp", "iat", "nbf"],
                                     "verify_aud": bool(config.clerk_audience)})
        user, session_id, party = claims["sub"], claims["sid"], claims.get("azp")
        if (not isinstance(user, str) or not USER_ID.fullmatch(user) or not isinstance(session_id, str)
                or not SESSION_ID.fullmatch(session_id) or claims.get("sts", "active") != "active"
                or (party is not None and party not in config.authorized_parties)):
            raise unauthorized()
        return user
    except (jwt.PyJWTError, ValueError, TypeError):
        raise unauthorized() from None


def profile_from_clerk(data: dict) -> tuple[str, str | None]:
    name = " ".join(str(data[field]).strip() for field in ("first_name", "last_name") if data.get(field)).strip()
    email = next((row["email_address"] for row in data.get("email_addresses", [])
                  if row.get("id") == data.get("primary_email_address_id")), None)
    return (name or data.get("username") or "Member")[:120], email[:254] if email else None


async def fetch_clerk_profile(clerk_id: str) -> tuple[str, str | None]:
    if not settings().clerk_secret_key:
        raise ApiError(503, "unavailable", "Account provisioning is unavailable.")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get("https://api.clerk.com/v1/users/" + clerk_id,
                                        headers={"Authorization": "Bearer " + settings().clerk_secret_key})
        if response.status_code == 404:
            raise unauthorized()
        response.raise_for_status()
        data = response.json()
        if data.get("id") != clerk_id or data.get("banned") is True or data.get("locked") is True:
            raise unauthorized()
        return profile_from_clerk(data)
    except (httpx.HTTPError, ValueError, TypeError):
        raise ApiError(503, "unavailable", "Account provisioning is unavailable.") from None


async def lock_identity(db: AsyncSession, clerk_id: str) -> None:
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:identity, 0))"), {"identity": clerk_id})


async def ensure_account(db: AsyncSession, clerk_id: str, name: str, email: str | None, sync: bool) -> UUID:
    existing = (await db.execute(select(User.c.id).where(User.c.clerkUserId == clerk_id))).scalar_one_or_none()
    if existing is None:
        existing = (await db.execute(insert(User).values(clerkUserId=clerk_id, displayName=name, email=email,
                                                          updatedAt=now()).returning(User.c.id))).scalar_one()
    elif sync:
        await db.execute(update(User).where(User.c.id == existing).values(displayName=name, email=email, updatedAt=now()))
    workspace = (await db.execute(select(Workspace.c.id).where(Workspace.c.userId == existing, Workspace.c.kind == "account"))).scalar_one_or_none()
    if workspace is None:
        workspace = (await db.execute(insert(Workspace).values(kind="account", userId=existing).returning(Workspace.c.id))).scalar_one()
        await db.execute(insert(UserSettings).values(workspaceId=workspace, updatedAt=now()))
    return workspace


async def account_for(db: AsyncSession, clerk_id: str) -> UUID:
    existing = (await db.execute(select(Workspace.c.id).join(User, User.c.id == Workspace.c.userId)
                                 .where(User.c.clerkUserId == clerk_id, Workspace.c.kind == "account"))).scalar_one_or_none()
    if existing is not None:
        return existing
    name, email = await fetch_clerk_profile(clerk_id)
    await lock_identity(db, clerk_id)
    deleted = (await db.execute(select(ClerkIdentityEvent.c.deletedAt)
                                .where(ClerkIdentityEvent.c.clerkUserId == clerk_id))).scalar_one_or_none()
    if deleted:
        raise unauthorized()
    return await ensure_account(db, clerk_id, name, email, False)


async def owner_for(db: AsyncSession, request: Request) -> Owner:
    authorization = request.headers.get("authorization")
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise unauthorized()
    else:
        token = request.cookies.get("__session")
    if token:
        clerk_id = await asyncio.to_thread(decode_session, token)
        owner = Owner(await account_for(db, clerk_id), "account")
        query = select(Workspace.c.id).where(Workspace.c.id == owner.id, Workspace.c.kind == "account")
    else:
        demo = demo_identity(request.cookies.get(DEMO_COOKIE))
        if not demo:
            raise unauthorized()
        owner = Owner(demo[0], "demo")
        query = select(Workspace.c.id).where(Workspace.c.id == owner.id, Workspace.c.kind == "demo",
                                             Workspace.c.expiresAt == demo[1], Workspace.c.expiresAt > now())
    if not (await db.execute(query.with_for_update())).scalar_one_or_none():
        raise unauthorized()
    return owner


async def apply_clerk_event(db: AsyncSession, event_id: str, kind: str, happened: datetime, data: dict) -> str:
    clerk_id = data.get("id")
    if not isinstance(clerk_id, str) or not USER_ID.fullmatch(clerk_id):
        raise ApiError(400, "invalid_input", "Webhook identity is invalid.")
    await lock_identity(db, clerk_id)
    result = await db.execute(pg_insert(WebhookReceipt).values(id=event_id).on_conflict_do_nothing().returning(WebhookReceipt.c.id))
    if result.scalar_one_or_none() is None:
        return "duplicate"
    lifecycle = (await db.execute(select(ClerkIdentityEvent).where(ClerkIdentityEvent.c.clerkUserId == clerk_id))).mappings().one_or_none()
    deleted = kind == "user.deleted"
    if lifecycle and (lifecycle["deletedAt"] or (not deleted and lifecycle["lastEventAt"] > happened)):
        return "stale"
    values = {"lastEventAt": happened, "deletedAt": happened if deleted else None}
    await db.execute(pg_insert(ClerkIdentityEvent).values(clerkUserId=clerk_id, **values)
                     .on_conflict_do_update(index_elements=[ClerkIdentityEvent.c.clerkUserId], set_=values))
    if deleted:
        await db.execute(delete(User).where(User.c.clerkUserId == clerk_id))
    else:
        await ensure_account(db, clerk_id, *profile_from_clerk(data), True)
    return "applied"


async def throttle(key: str, maximum: int, seconds: int) -> None:
    current = now()
    expiry = current + timedelta(seconds=seconds)
    statement = text("""
        INSERT INTO untangle."RateLimitBucket" ("key", "count", "expiresAt") VALUES (:key, 1, :expiry)
        ON CONFLICT ("key") DO UPDATE SET
            "count" = CASE WHEN "RateLimitBucket"."expiresAt" <= :current THEN 1
                          ELSE LEAST("RateLimitBucket"."count" + 1, :cap) END,
            "expiresAt" = CASE WHEN "RateLimitBucket"."expiresAt" <= :current THEN :expiry ELSE "RateLimitBucket"."expiresAt" END
        RETURNING "count", "expiresAt"
    """)
    async with rate_sessions().begin() as tx:
        count, until = (await tx.execute(statement, {"key": key, "current": current, "expiry": expiry, "cap": maximum + 1})).one()
    if count > maximum:
        retry = max(1, int((until - current).total_seconds()) + 1)
        raise ApiError(429, "rate_limited", "Too many requests. Try again shortly.", {"Retry-After": str(retry)})

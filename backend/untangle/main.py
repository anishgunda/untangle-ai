import hashlib
import hmac
import logging
from os import getenv
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import JSONResponse, RedirectResponse
from svix.webhooks import Webhook, WebhookVerificationError

from . import analytics, billing_import, extension_bridge, live_browser, records
from .agent import AgentContext, active_task, get_provider
from .config import settings
from .db import rate_sessions, session, sessions
from .errors import ApiError
from .cloud_browser import check_access, close_connections
from .h_agents import h_client, h_request, use_h_client
from .middleware import PRIVATE_HEADERS, RequestGuards, error_response
from .models import CancellationTask, Workspace
from .schemas import (
    ActivityOut, ActivityQuery, ApprovalInput, Currency, Envelope, EventOut, Page, Preferences, ProfileOut,
    RenewalOut, SavingsOut, SettingsOut, SpendingOut, SubscriptionInput, SubscriptionOut, SubscriptionPatch,
    SubscriptionQuery, SummaryOut, TaskInput, TaskOut, WorkspaceOut,
)
from .security import DEMO_COOKIE, DEMO_SECONDS, Owner, apply_clerk_event, demo_identity, now, owner_for, sign_demo, throttle

logger = logging.getLogger("untangle")
Tx = Annotated[AsyncSession, Depends(session, scope="function")]

router = APIRouter(prefix="/api/v1")


async def identity(request: Request, db: Tx) -> Owner:
    return await owner_for(db, request)


Viewer = Annotated[Owner, Depends(identity, scope="function")]


def data(payload):
    return {"data": payload}


@router.get("/health")
async def health(request: Request, response: Response):
    async with sessions().begin() as tx:
        await tx.execute(text("SELECT 1"))
    if revision := getenv("RENDER_GIT_COMMIT"):
        response.headers["X-Untangle-Revision"] = revision
    return data({"status": "ok", "hAgents": request.app.state.h_agents, "browserService": request.app.state.browser_service,
                 "browserMode": "cloud" if settings().cloud_browser_ready else "extension"})


@router.get("/workspace", response_model=Envelope[WorkspaceOut], response_model_exclude_none=True)
async def workspace(db: Tx, owner: Viewer, subscription: UUID | None = None):
    return data(await analytics.workspace(db, owner, subscription))


@router.get("/profile", response_model=Envelope[ProfileOut])
async def profile(db: Tx, owner: Viewer):
    prefs = await records.preferences(db, owner)
    return data({"mode": owner.mode, "workspaceId": owner.id, "displayName": prefs["name"], "email": prefs["email"] or None})


@router.get("/subscriptions", response_model=Envelope[Page[SubscriptionOut]], response_model_exclude_none=True)
async def list_subscriptions(db: Tx, owner: Viewer, query: Annotated[SubscriptionQuery, Query()]):
    return data(await records.listed_subscriptions(db, owner, query))


@router.post("/subscriptions", response_model=Envelope[SubscriptionOut], response_model_exclude_none=True, status_code=201)
async def add_subscription(db: Tx, owner: Viewer, value: SubscriptionInput):
    await throttle(f"subscriptions:{owner.id}", 120, 60)
    return data(records.subscription_view(await records.create_subscription(db, owner, value)))


@router.get("/subscriptions/{identifier}", response_model=Envelope[SubscriptionOut], response_model_exclude_none=True)
async def get_subscription(db: Tx, owner: Viewer, identifier: UUID):
    return data(records.subscription_view(await records.get_subscription(db, owner, identifier)))


@router.patch("/subscriptions/{identifier}", response_model=Envelope[SubscriptionOut], response_model_exclude_none=True)
async def edit_subscription(db: Tx, owner: Viewer, identifier: UUID, patch: SubscriptionPatch):
    await throttle(f"subscriptions:{owner.id}", 120, 60)
    return data(records.subscription_view(await records.update_subscription(db, owner, identifier, patch)))


@router.delete("/subscriptions/{identifier}", response_model=Envelope[None])
async def delete_subscription(db: Tx, owner: Viewer, identifier: UUID):
    await throttle(f"subscriptions:{owner.id}", 120, 60)
    item = await records.get_subscription(db, owner, identifier)
    context = AgentContext(db, owner)
    running = await active_task(context, identifier)
    if running:
        mode = (await db.execute(select(CancellationTask.c.mode).where(
            CancellationTask.c.workspaceId == owner.id, CancellationTask.c.id == running,
        ))).scalar_one()
        if mode == "live":
            raise ApiError(409, "live_task_active", "Stop the live cancellation before deleting this subscription.")
        await get_provider().cancel_task(context, running)
    await records.remove_subscription(db, owner, item)
    return data(None)


@router.get("/dashboard/summary", response_model=Envelope[SummaryOut])
async def summary(db: Tx, owner: Viewer):
    return data(await analytics.summary(db, owner))


@router.get("/dashboard/spending", response_model=Envelope[SpendingOut])
async def spending(db: Tx, owner: Viewer, currency: Currency | None = None):
    return data(await analytics.spending(db, owner, currency))


@router.get("/dashboard/upcoming-renewals", response_model=Envelope[list[RenewalOut]], response_model_exclude_none=True)
async def renewals(db: Tx, owner: Viewer):
    return data(await analytics.renewals(db, owner))


@router.get("/savings", response_model=Envelope[SavingsOut], response_model_exclude_none=True)
async def savings(db: Tx, owner: Viewer, currency: Currency | None = None):
    return data(await analytics.savings(db, owner, currency))


@router.get("/activity", response_model=Envelope[Page[ActivityOut]], response_model_exclude_none=True)
async def activity(db: Tx, owner: Viewer, query: Annotated[ActivityQuery, Query()]):
    return data(await records.list_activity(db, owner, query))


@router.get("/settings", response_model=Envelope[SettingsOut])
async def get_settings(db: Tx, owner: Viewer):
    return data(await records.preferences(db, owner))


@router.patch("/settings", response_model=Envelope[SettingsOut])
async def patch_settings(db: Tx, owner: Viewer, patch: Preferences):
    await throttle(f"settings:{owner.id}", 60, 60)
    return data(await records.update_preferences(db, owner, patch))


@router.post("/tasks/cancel", response_model=Envelope[TaskOut], response_model_exclude_none=True, status_code=201)
async def start_task(db: Tx, owner: Viewer, value: TaskInput):
    await throttle(f"task-start:{owner.id}", 20, 60)
    return data(await get_provider().start_task(AgentContext(db, owner), value.subscriptionId, value.scenario))


@router.get("/tasks/{identifier}", response_model=Envelope[TaskOut], response_model_exclude_none=True)
async def get_task(db: Tx, owner: Viewer, identifier: UUID):
    return data(await get_provider().get_task(AgentContext(db, owner), identifier))


@router.get("/tasks/{identifier}/events", response_model=Envelope[list[EventOut]])
async def events(db: Tx, owner: Viewer, identifier: UUID):
    return data(await get_provider().get_events(AgentContext(db, owner), identifier))


async def control(owner: Owner) -> None:
    await throttle(f"task-control:{owner.id}", 90, 60)


@router.post("/tasks/{identifier}/pause", response_model=Envelope[TaskOut], response_model_exclude_none=True)
async def pause(db: Tx, owner: Viewer, identifier: UUID):
    await control(owner)
    return data(await get_provider().pause_task(AgentContext(db, owner), identifier))


@router.post("/tasks/{identifier}/resume", response_model=Envelope[TaskOut], response_model_exclude_none=True)
async def resume(db: Tx, owner: Viewer, identifier: UUID):
    await control(owner)
    return data(await get_provider().resume_task(AgentContext(db, owner), identifier))


@router.post("/tasks/{identifier}/approve", response_model=Envelope[TaskOut], response_model_exclude_none=True)
async def approve(db: Tx, owner: Viewer, identifier: UUID, value: ApprovalInput):
    await control(owner)
    return data(await get_provider().submit_approval(AgentContext(db, owner), identifier, value.approvalId, True))


@router.post("/tasks/{identifier}/reject", response_model=Envelope[TaskOut], response_model_exclude_none=True)
async def reject(db: Tx, owner: Viewer, identifier: UUID, value: ApprovalInput):
    await control(owner)
    return data(await get_provider().submit_approval(AgentContext(db, owner), identifier, value.approvalId, False))


@router.post("/tasks/{identifier}/login", response_model=Envelope[TaskOut], response_model_exclude_none=True)
async def login(db: Tx, owner: Viewer, identifier: UUID):
    await control(owner)
    return data(await get_provider().simulate_login(AgentContext(db, owner), identifier))


@router.post("/tasks/{identifier}/exit", response_model=Envelope[TaskOut], response_model_exclude_none=True)
async def exit_task(db: Tx, owner: Viewer, identifier: UUID):
    await control(owner)
    return data(await get_provider().cancel_task(AgentContext(db, owner), identifier))


def demo_response(navigation: bool, status: int) -> Response:
    return (RedirectResponse("/dashboard", status_code=303, headers=PRIVATE_HEADERS) if navigation
            else JSONResponse(data({"mode": "demo"}), status_code=status, headers=PRIVATE_HEADERS))


@router.post("/demo/session", responses={303: {"description": "Redirect to the dashboard after a browser submission"}})
async def open_demo(request: Request, db: Tx):
    config = settings()
    navigation = "text/html" in request.headers.get("accept", "")
    try:
        if len(config.demo_session_secret) < 32:
            raise ApiError(503, "unavailable", "Interactive demo is unavailable.")
        demo = demo_identity(request.cookies.get(DEMO_COOKIE))
        if demo:
            existing = (await db.execute(select(Workspace.c.id).where(
                Workspace.c.id == demo[0], Workspace.c.kind == "demo", Workspace.c.expiresAt == demo[1],
                Workspace.c.expiresAt > now(),
            ))).scalar_one_or_none()
            if existing:
                return demo_response(navigation, 200)
        client = request.client.host if request.client else "unknown"
        digest = hmac.new(config.demo_session_secret.encode(), client.encode(), hashlib.sha256).hexdigest()
        await throttle("demo:" + digest, 20, 60)
        identifier, expiry = await records.start_demo(db)
        response = demo_response(navigation, 201)
        response.set_cookie(DEMO_COOKIE, sign_demo(identifier, expiry), max_age=DEMO_SECONDS,
                            httponly=True, secure=config.demo_cookie_secure, samesite="lax", path="/")
        return response
    except ApiError as error:
        if navigation and error.status in (429, 503):
            status = "busy" if error.status == 429 else "unavailable"
            return RedirectResponse("/sign-in?demo_error=" + status, status_code=303, headers=PRIVATE_HEADERS)
        raise


async def clear_demo(request: Request, response: Response, db: AsyncSession) -> None:
    demo = demo_identity(request.cookies.get(DEMO_COOKIE))
    if demo:
        await db.execute(delete(Workspace).where(Workspace.c.id == demo[0], Workspace.c.kind == "demo",
                                                 Workspace.c.expiresAt == demo[1]))
    response.delete_cookie(DEMO_COOKIE, path="/", httponly=True, secure=settings().demo_cookie_secure, samesite="lax")


@router.delete("/demo/session", response_model=Envelope[None])
async def close_demo(request: Request, response: Response, db: Tx):
    await clear_demo(request, response, db)
    return data(None)


@router.post("/demo/session/exit", responses={303: {"description": "Redirect to sign-in after exiting the demo"}})
async def exit_demo(request: Request, db: Tx):
    response = RedirectResponse("/sign-in", status_code=303, headers=PRIVATE_HEADERS)
    await clear_demo(request, response, db)
    return response


@router.post("/demo/reset", response_model=Envelope[None])
async def reset_demo(db: Tx, owner: Viewer):
    await throttle(f"reset:{owner.id}", 6, 60)
    await records.reset_demo(db, owner)
    return data(None)


@router.post("/webhooks/clerk")
async def webhook(request: Request, db: Tx):
    secret = settings().clerk_webhook_signing_secret
    if not secret:
        raise ApiError(503, "unavailable", "Webhook verification is unavailable.")
    try:
        event = Webhook(secret).verify(await request.body(), dict(request.headers))
    except (WebhookVerificationError, ValueError, UnicodeError):
        raise ApiError(400, "invalid_signature", "Webhook signature is invalid.") from None
    kind = event.get("type")
    if kind not in ("user.created", "user.updated", "user.deleted"):
        return data({"received": True})
    event_id = request.headers.get("svix-id") or request.headers.get("webhook-id")
    try:
        if not event_id or len(event_id) > 128 or type(event["timestamp"]) is not int or not isinstance(event["data"], dict):
            raise ValueError
        happened = datetime.fromtimestamp(event["timestamp"] / 1000, tz=UTC).replace(tzinfo=None)
    except (TypeError, KeyError, ValueError, OverflowError, OSError):
        raise ApiError(400, "invalid_input", "Webhook input is invalid.") from None
    return data({"result": await apply_clerk_event(db, event_id, kind, happened, event["data"])})


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with h_client() as client:
        app.state.h_client = client
        try:
            with use_h_client(client):
                await check_integrations(app)
            yield
        finally:
            app.state.h_client = None
            await close_connections()
            for factory in (sessions, rate_sessions):
                if factory.cache_info().currsize:
                    await factory().kw["bind"].dispose()
                    factory.cache_clear()


async def check_integrations(app: FastAPI):
    app.state.h_agents = "not_configured"
    app.state.browser_service = "not_configured"
    if settings().hai_api_key:
        try:
            await h_request("GET", "agents")
        except ApiError as error:
            app.state.h_agents = "unavailable"
            logger.warning("H Agents startup check failed (%s)", error.code)
        else:
            app.state.h_agents = "connected"
    if settings().cloud_browser_ready:
        try:
            await check_access()
        except ApiError as error:
            app.state.browser_service = "unavailable"
            logger.warning("Browserbase startup check failed (%s)", error.code)
        else:
            app.state.browser_service = "connected"


def create_app() -> FastAPI:
    app = FastAPI(title="Untangle AI", version="1.0", lifespan=lifespan,
                  docs_url="/api/v1/docs", redoc_url="/api/v1/redoc", openapi_url="/api/v1/openapi.json",
                  swagger_ui_oauth2_redirect_url=None)

    @app.exception_handler(ApiError)
    async def handle_api_error(_request, error):
        return error_response(error)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def handle_invalid(_request, error):
        first = error.errors()[0]
        return error_response(ApiError(400, "invalid_input", first.get("msg", "Invalid request.")))

    @app.middleware("http")
    async def disable_caching(request: Request, call_next):
        try:
            with use_h_client(getattr(request.app.state, "h_client", None)):
                response = await call_next(request)
        except Exception as error:
            logger.error("Untangle API failure (%s)", type(error).__name__)
            response = error_response(ApiError(500, "internal_error", "The request could not be completed."))
        if request.url.path.startswith("/api/v1/"):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    app.include_router(router)
    app.include_router(live_browser.router)
    app.include_router(extension_bridge.router)
    app.add_middleware(RequestGuards)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings().origins), allow_credentials=True,
                       allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
                       allow_headers=["Authorization", "Content-Type"], expose_headers=["Retry-After"])
    return app


app = create_app()

"""Authenticated coordination for a single customer-controlled provider tab."""
import asyncio
import re
import time
from datetime import UTC, datetime, timedelta
from importlib.util import find_spec
from secrets import compare_digest, token_hex
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .billing_options import proposal
from .agent import APPROVAL_TYPE, TERMINAL, AgentContext, active_task, approval_scope, owned_task, task_scope, task_view
from .cloud_browser import create_browser, operate_browser, preview_url, provider_origin, release_browser
from .browser_observation import FIELDS, ControlEvidence, FieldEvidence, Page, SAFE_ACTIONS, classify, discover, fingerprint, fresh
from .config import settings
from .db import session
from .errors import ApiError, missing
from .h_agents import h_request, start_h_session
from .models import ActivityEvent, BrowserCandidate, Workspace, AgentApproval, AgentEvent, CancellationConfirmation, CancellationTask, LiveBrowserRun, Subscription
from .provider_routes import cacheable_url, get_cached_cancel_url, invalidate_cached_cancel_url, public_route, save_cached_cancel_url, scoped_url
from .records import audit, get_subscription, plan_filter, revision
from .schemas import Envelope, Input
from .security import Owner, iso, now, owner_for, throttle

router = APIRouter(prefix="/api/v1/live-cancellations")
Tx = Annotated[AsyncSession, Depends(session, scope="function")]
MESSAGES = {
    "open_billing": "Returning to the original billing page.", "observe_page": "Reading the provider page.", "click_element": "Following a membership link.",
    "highlight_element": "Highlighting a control on the provider page.", "scroll_page": "Reading more of the provider page.",
    "verify_cancellation": "Checking the provider for confirmation.",
}
SAFE_DATE = r"\b(?:19|20)\d{2}-\d{2}-\d{2}\b"
SENSITIVE = re.compile(SAFE_DATE + r"|[^\s@]+@[^\s@]+|(?:\d[ .()-]?){7,}|https?://\S+|\b(?:password|passcode|token|otp|secret)\s*[:=]\s*\S+", re.I)
FIXTURE = "http://127.0.0.1:4173"
GRAMMARLY = "https://account.grammarly.com/subscription"
SPOTIFY = "https://www.spotify.com/account/subscription/manage/"


def clean(value: str) -> str:
    return SENSITIVE.sub(lambda match: match.group() if re.fullmatch(SAFE_DATE, match.group()) else "[redacted]",
                         " ".join(value.split()))[:220]


def origin_for(value: str) -> str:
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError:
        return ""
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        return ""
    return origin if parsed.scheme == "https" or origin == FIXTURE else ""


def provider_destination(value: str) -> str | None:
    origin = origin_for(value)
    config = settings()
    if not origin or origin.lower() in (item.lower() for item in config.origins):
        return None
    if origin == FIXTURE and not config.live_browser_local_fixture:
        return None
    parsed = urlsplit(value)
    if origin.lower() in ("https://grammarly.com", "https://www.grammarly.com", "https://app.grammarly.com"):
        return GRAMMARLY
    # Spotify Support links directly to Manage your plan for directly billed memberships.
    if origin.lower() in ("https://spotify.com", "https://www.spotify.com") and parsed.path.rstrip("/") in ("", "/account"):
        return SPOTIFY
    if origin.lower() in ("https://amazon.com", "https://amazon.co.uk"):
        return f"https://www.{parsed.netloc.lower()}{parsed.path or '/'}"
    return f"{origin.lower()}{parsed.path or '/'}"


def unavailable_message(website: str, destination: str | None) -> str | None:
    if not website:
        return "Add the provider’s website to this subscription before starting."
    if not destination:
        return "Use an HTTPS link to the provider’s website or billing page."
    if not settings().hai_api_key:
        return "The live cancellation service is unavailable right now."
    return None


class PairIdentity(Input):
    extension: str = Field(pattern=r"^[a-p]{32}$")
    instance: str = Field(pattern=r"^[a-f0-9]{64}$")


class Start(Input):
    subscriptionId: UUID | None = None
    candidateId: UUID | None = None
    billingUrl: str | None = Field(default=None, max_length=300)
    browserMode: Literal["extension", "cloud"] | None = None
    pairing: PairIdentity | None = None
    objective: Literal["inspect", "cancel", "balance"] = "cancel"


class Candidate(Input):
    provider: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=1, max_length=300)
    receiptDetails: str | None = Field(default=None, max_length=600)


class LiveAvailability(Input):
    available: bool
    providerUrl: str | None
    message: str | None
    task: dict | None
    browserMode: Literal["extension", "cloud"]
    cloudAvailable: bool = False


class Grant(Input):
    capability: str = Field(pattern=r"^[a-f0-9]{64}$")


class Element(Input):
    id: str = Field(pattern=r"^[a-f0-9-]{36}:\d{1,2}$")
    role: Literal["link", "button"]
    label: str = Field(max_length=160)
    navigable: bool


class BrowserResult(Grant):
    callId: str = Field(max_length=150)
    state: Literal["ok", "blocked", "auth", "stale", "error"]
    reason: Literal["outside_provider", "billing_redirect", "auth_redirect", "unsafe_url", "repeated_url"] | None = None
    page: Page | None = None
    observation_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    controls: list[ControlEvidence] = Field(default_factory=list, max_length=24)
    facts: list[FieldEvidence] = Field(default_factory=list, max_length=18)
    offers: list[Annotated[str, Field(max_length=220)]] = Field(default_factory=list, max_length=5)
    lines: list[Annotated[str, Field(max_length=220)]] = Field(default_factory=list, max_length=24)
    elements: list[Element] = Field(default_factory=list, max_length=40)
    evidence: list[Annotated[str, Field(max_length=220)]] = Field(default_factory=list, max_length=8)

    def observation(self) -> dict:
        if self.state != "ok":
            return {"state": self.state, **({"reason": self.reason} if self.reason else {}),
                    **({"navigation_state": authentication_state(self.reason)} if self.state == "auth" else {})}
        visible = {"state": self.state, "lines": [clean(line) for line in self.lines]}
        if self.page and self.observation_id:
            return visible | {
                "observation_id": self.observation_id,
                "page": self.page.model_dump(exclude={"path"}),
                "controls": [{"id": control.id, "label": clean(control.label), "role": control.role,
                              "action_class": control.action_class,
                              **({"url": destination} if control.action_class == "SAFE_NAVIGATION" and (destination := public_route(
                                  self.page.origin + control.destination, self.page.origin)) else {})} for control in self.controls],
                "subscription": discover(self.facts, self.observation_id, origin=self.page.origin, offers=self.offers),
            }
        return visible | {"elements": [element.model_dump() | {"label": clean(element.label)} for element in self.elements]}


class Control(Grant):
    action: Literal["pause", "resume", "take_control", "ready", "open_billing", "approve", "stop"]
    approvalId: UUID | None = None


def scope(owner: Owner, task_id: UUID):
    return (LiveBrowserRun.c.workspaceId == owner.id, LiveBrowserRun.c.taskId == task_id)


async def account(request: Request, db: Tx) -> Owner:
    owner = await owner_for(db, request)
    if owner.mode != "account":
        raise ApiError(403, "account_required", "Sign in to start a live cancellation.")
    return owner


Viewer = Annotated[Owner, Depends(account, scope="function")]


async def run_for(ctx, task_id, *, lock=False):
    query = select(LiveBrowserRun).where(*scope(ctx.owner, task_id))
    row = (await ctx.db.execute(query.with_for_update() if lock else query)).mappings().one_or_none()
    if row is None:
        raise missing("Live cancellation")
    task = await owned_task(ctx, task_id)
    return task, dict(row)


async def save_run(ctx, run, **values):
    await ctx.db.execute(update(LiveBrowserRun).where(*scope(ctx.owner, run["taskId"])).values(**values))
    run.update(values)


async def change(ctx, task, status, message, **values):
    at = now()
    row = (await ctx.db.execute(update(CancellationTask).where(*task_scope(ctx, task["id"]))
           .values(status=status, updatedAt=at, completedAt=at if status in TERMINAL else None, **values)
           .returning(CancellationTask))).mappings().one()
    await ctx.db.execute(insert(AgentEvent).values(taskId=row["id"], eventType="live", status=status, message=message, createdAt=at))
    return row


async def view(ctx, task, run):
    payload = await task_view(ctx, task)
    payload["approval"] = (dict(payload["approval"], title="Review and confirm on provider website")
                           if payload["approval"] else None)
    pending = run["pending"]
    context = run["pageContext"] or {}
    payload.update(objective=context.get("objective", "cancel"), proposal=context.get("proposal"), prepared=context.get("prepared", False), termsKey=terms_key(context.get("proposal")), candidateId=run.get("candidateId"),
                   launchUrl=context.get("cached_route") or task["providerUrl"], providerUrl=task["providerUrl"], capability=run["capability"], expiresAt=iso(run["expiresAt"]),
                   outcome=run["outcome"], command=None, browserMode=run["browserMode"],
                   browserReady=bool(run["browserTargetId"]) and task["status"] not in TERMINAL,
                   discovery=run["discovery"], phase=context.get("phase"), blockedReason=context.get("blockedReason"),
                   cache_hit=context.get("route_status") == "hit", route_status=context.get("route_status", "miss"),
                   navigation_state=context.get("navigation_state"))
    payload["paired"] = bool(context.get("bridge"))
    if not payload["paired"] and run["browserMode"] == "extension" and task["status"] in ("running", "verifying") and pending and pending.get("dispatch"):
        payload["command"] = pending["dispatch"]
    return {"data": payload}


def authorize(run, supplied):
    if not compare_digest(run["capability"], supplied):
        raise missing("Live cancellation")
    if run["expiresAt"] <= now():
        raise ApiError(409, "task_expired", "The browser connection expired. Stop this task and start again.")


async def finish(ctx, task, run, status, message, outcome):
    if run["browserSessionId"]:
        try:
            await release_browser(run["browserSessionId"])
        except ApiError:
            # The provider's bounded session timeout still applies if release is unavailable.
            pass
    await save_run(ctx, run, pending=None, outcome=outcome)
    item = await get_subscription(ctx.db, ctx.owner, task["subscriptionId"]) if task["subscriptionId"] else None
    activity = {"completed": "completed", "failed": "failed", "cancelled": "exited"}[status]
    context = run["pageContext"] or {}
    option = context.get("proposal")
    if status == "completed" and option and outcome in ("scheduled", "immediate", "renewal_disabled", "downgrade_scheduled", "offer_accepted"):
        before, after = option["current"], option["next"]
        annual = before["annualMinor"] - (after["annualMinor"] if after else 0)
        await ctx.db.execute(insert(ActivityEvent).values(workspaceId=ctx.owner.id, subscriptionId=task["subscriptionId"],
            eventType="completed", title=context.get("target_service") or "Subscription", description=message,
            metadata={"simulated": False, "currency": before["currency"], "annualMinor": max(0, annual)}, createdAt=now()))
    elif item and outcome not in ("downgrade_scheduled", "offer_accepted", "already_inactive"):
        await audit(ctx.db, item, activity, message, simulated=False)
    return await change(ctx, task, status, message)


async def stop(ctx, task, run):
    if task["status"] in TERMINAL:
        return task
    message = "Stopped live cancellation."
    if run["sessionId"]:
        try:
            await h_request("DELETE", f"sessions/{run['sessionId']}")
        except ApiError:
            message = "Closed Untangle browser access. H could not confirm the session stopped."
    return await finish(ctx, task, run, "cancelled", message, "unverified")


async def release_agent(run):
    if run["sessionId"]:
        try:
            await h_request("DELETE", f"sessions/{run['sessionId']}")
        except ApiError:
            # The session has its own expiry even if the provider cannot stop it immediately.
            pass


@router.get("/subscriptions/{subscription_id}", response_model=Envelope[LiveAvailability])
async def current(db: Tx, owner: Viewer, subscription_id: UUID):
    item = await get_subscription(db, owner, subscription_id)
    url = item["websiteUrl"] or ""
    destination = provider_destination(url)
    message = unavailable_message(url, destination)
    task_id = (await db.execute(select(LiveBrowserRun.c.taskId).join(CancellationTask)
               .where(LiveBrowserRun.c.workspaceId == owner.id, LiveBrowserRun.c.subscriptionId == subscription_id)
               .order_by(CancellationTask.c.createdAt.desc()).limit(1))).scalar_one_or_none()
    ctx = AgentContext(db, owner)
    task = (await view(ctx, *(await run_for(ctx, task_id))))["data"] if task_id else None
    return {"data": {"available": message is None, "providerUrl": destination, "message": message, "task": task,
                     "cloudAvailable": browser_mode(destination) == "cloud", "browserMode": browser_mode(destination)}}


def browser_mode(destination):
    return "cloud" if settings().cloud_browser_ready and destination and destination.startswith("https://") else "extension"


@router.post("/candidates")
async def candidate(db: Tx, owner: Viewer, body: Candidate):
    url = provider_destination(body.url)
    if not url:
        raise ApiError(422, "billing_url", "Enter the official billing URL without tokens or query parameters.")
    await throttle(f"browser-candidate:{owner.id}", 40, 60)
    name = body.provider.strip()
    stmt = pg_insert(BrowserCandidate).values(workspaceId=owner.id, provider=name, url=url, receiptDetails=body.receiptDetails)
    changes = {"receiptDetails": body.receiptDetails} if body.receiptDetails else {"provider": name}
    row = (await db.execute(stmt.on_conflict_do_update(index_elements=["workspaceId", "provider", "url"],
                            set_=changes).returning(BrowserCandidate))).mappings().one()
    return {"data": {"id": row["id"], "provider": name, "url": url}}


@router.get("/work")
async def current_work(db: Tx, owner: Viewer):
    ctx = AgentContext(db, owner)
    runs = (await db.execute(select(LiveBrowserRun.c.taskId).join(CancellationTask, CancellationTask.c.id == LiveBrowserRun.c.taskId)
            .outerjoin(Subscription, Subscription.c.id == CancellationTask.c.subscriptionId)
            .where(LiveBrowserRun.c.workspaceId == owner.id, Subscription.c.deletedAt.is_(None)).order_by(CancellationTask.c.createdAt.desc()).limit(40))).scalars()
    candidates = (await db.execute(select(BrowserCandidate).where(BrowserCandidate.c.workspaceId == owner.id))).mappings()
    return {"data": {"tasks": [(await view(ctx, *(await run_for(ctx, key))))["data"] for key in runs],
                     "candidates": [{"id": c["id"], "provider": c["provider"], "url": c["url"], "receiptDetails": c["receiptDetails"]} for c in candidates],
                     "cloud": settings().cloud_browser_ready, "fixture": settings().live_browser_local_fixture,
                     "receipt": bool(settings().textract_region and find_spec("boto3")), "h": bool(settings().hai_api_key)}}


@router.post("")
async def start(db: Tx, owner: Viewer, body: Start):
    await throttle(f"live-start:{owner.id}", 10, 60)
    ctx = AgentContext(db, owner)
    # Serialize task creation against another live start for this subscription.
    await db.execute(select(Workspace.c.id).where(Workspace.c.id == owner.id).with_for_update())
    if bool(body.subscriptionId) == bool(body.candidateId):
        raise ApiError(422, "target", "Choose one provider account.")
    item = None
    target_service = ""
    if body.subscriptionId:
        item = await get_subscription(db, owner, body.subscriptionId)
        url = body.billingUrl or item["websiteUrl"] or ""
        target_service = item["providerName"]
    else:
        row = (await db.execute(select(BrowserCandidate.c.url, BrowserCandidate.c.provider).where(BrowserCandidate.c.id == body.candidateId,
                              BrowserCandidate.c.workspaceId == owner.id))).one_or_none()
        if not row:
            raise missing("Provider")
        url, target_service = row
    destination = provider_destination(url)
    if message := unavailable_message(url, destination):
        raise ApiError(409, "provider_unavailable", message)
    if item and (item["status"] != "active" or not item["autoRenew"]):
        raise ApiError(409, "already_cancelled", "This subscription is cancelled or already has renewal disabled.")
    existing = await active_task(ctx, item["id"]) if item else await db.scalar(select(LiveBrowserRun.c.taskId)
        .join(CancellationTask, CancellationTask.c.id == LiveBrowserRun.c.taskId)
        .where(LiveBrowserRun.c.workspaceId == owner.id, LiveBrowserRun.c.candidateId == body.candidateId,
               CancellationTask.c.status.not_in(TERMINAL)))
    if existing:
        task, run = await run_for(ctx, existing)
        context = run["pageContext"] or {}
        if body.browserMode and (run["pageContext"] or {}).get("objective", "cancel") != body.objective:
            raise ApiError(409, "active_task", "Resume the existing task for this account before starting another action.")
        if body.pairing and (binding := context.get("bridge")) and any(
                binding.get(key) != value for key, value in body.pairing.model_dump().items()):
            raise ApiError(409, "extension_changed", "Stop the existing task before starting it in this Chrome profile.")
        return await view(ctx, task, run)
    at = now()
    mode = body.browserMode or browser_mode(destination)
    if body.pairing and (mode != "extension" or (origin_for(destination) != FIXTURE and not scoped_url(origin_for(destination) + "/", destination))):
        raise ApiError(400, "invalid_origin", "Choose a public HTTPS billing website for the extension.")
    if mode == "cloud" and browser_mode(destination) != "cloud":
        raise ApiError(409, "cloud_unavailable", "The hosted browser is unavailable for this provider.")
    domain = urlsplit(destination).hostname
    cached = await get_cached_cancel_url(db, domain) if scoped_url(destination, destination) else None
    task = (await db.execute(insert(CancellationTask).values(
        workspaceId=owner.id, subscriptionId=body.subscriptionId, providerUrl=destination, mode="live", status="starting",
        scenario="standard", stage="account", startedAt=at, updatedAt=at,
    ).returning(CancellationTask))).mappings().one()
    run = (await db.execute(insert(LiveBrowserRun).values(
        taskId=task["id"], workspaceId=owner.id, subscriptionId=body.subscriptionId, candidateId=body.candidateId, capability=token_hex(32),
        expiresAt=at + timedelta(minutes=15), browserMode=mode,
        pageContext={"source_website": (item["websiteUrl"] or "") if item else None,
                     "target_service": target_service, "objective": body.objective, "protocol": 3 if body.browserMode else 2,
                     "route_status": "checking" if cached else "miss", "cached_route": cached,
                     **({"bridge": body.pairing.model_dump()} if body.pairing else {})},
    ).returning(LiveBrowserRun))).mappings().one()
    if item:
        await audit(db, item, "attempt", "Started a billing inspection" if body.objective == "inspect" else "Started a live cancellation")
    return await view(ctx, task, run)


@router.get("/{task_id}/preview")
async def browser_preview(db: Tx, owner: Viewer, task_id: UUID):
    await throttle(f"live-preview:{owner.id}", 20, 60)
    task, run = await run_for(AgentContext(db, owner), task_id)
    if not run["browserTargetId"] or not run["browserSessionId"] or task["status"] in TERMINAL or run["expiresAt"] <= now():
        raise missing("Live browser")
    return {"data": {"url": await preview_url(run["browserSessionId"], run["browserTargetId"])}}


def dispatch(call):
    name, args, call_id = call.get("tool_name"), call.get("args"), call.get("id")
    if not isinstance(call_id, str) or not 1 <= len(call_id) <= 150 or not isinstance(args, dict):
        return None
    if name in {"click_element", "highlight_element"}:
        element = args.get("element")
        if not isinstance(element, str) or not re.fullmatch(r"[a-f0-9-]{36}:\d{1,2}", element):
            return None
        return {"id": call_id, "tool": name, "element": element}
    if name == "scroll_page" and args.get("direction") in ("up", "down"):
        return {"id": call_id, "tool": name, "direction": args["direction"]}
    if name == "navigate_to_url" and isinstance(args.get("url"), str):
        return {"id": call_id, "tool": name, "url": args["url"]}
    if name in {"observe_page", "verify_cancellation"}:
        return {"id": call_id, "tool": name}
    return None


async def answer(ctx, run, call, result):
    if not (run["pending"] or {}).get("local"):
        await h_request("POST", f"sessions/{run['sessionId']}/tool_results",
                        {"kind": "tool_result", "tool_req": call, "result": result})
    await save_run(ctx, run, pending=None, answered=[*run["answered"], call["id"]])


BLOCK_MESSAGES = {
    "AUTH_REQUIRED": "Complete sign-in or the security check in the live browser.",
    "UNSAFE_EXTERNAL_PAGE": "The browser left the provider. Return to billing when it is safe to do so.",
    "NO_CANCELLATION_PATH_FOUND": "The agent did not find a new route. Open the subscription or cancellation settings in the live browser.",
    "MANUAL_ONLY_STEP": "Complete the requested step in the live browser.",
    "SESSION_EXPIRED": "The browser session ended. Start a new cancellation.",
    "UNKNOWN_PAGE_STATE": "The browser did not return a usable page. Check it in the live browser.",
}


def authentication_state(reason):
    if reason == "auth_redirect":
        return "AUTHENTICATION_IN_PROGRESS"
    if reason in ("outside_provider", "billing_redirect"):
        return "UNEXPECTED_EXTERNAL_PAGE"
    return "AUTHENTICATION_REQUIRED"


async def wait_for_auth(ctx, task, run, reason):
    state = authentication_state(reason)
    blocked = "UNSAFE_EXTERNAL_PAGE" if state == "UNEXPECTED_EXTERNAL_PAGE" else "AUTH_REQUIRED"
    message = "Finish the provider sign-in in the live browser, then check and continue." if state == "AUTHENTICATION_IN_PROGRESS" else None
    return await mark_waiting(ctx, task, run, blocked, message, state)


async def mark_waiting(ctx, task, run, reason, message=None, navigation_state=None):
    context = dict(run["pageContext"] or {})
    context.update(phase="waiting_for_customer", blockedReason=reason, controls=[], ready_probe=None)
    if navigation_state:
        context["navigation_state"] = navigation_state
    await save_run(ctx, run, pageContext=context)
    return await change(ctx, task, "waiting_for_login", message or BLOCK_MESSAGES[reason],
                        pausedFrom=(task.get("pausedFrom") or "running") if task["status"] == "waiting_for_login" else task["status"])


def browser_command(run, command, provider=None):
    context = run["pageContext"] or {}
    if command["tool"] == "navigate_to_url":
        url = public_route(command.get("url"), provider)
        if not url:
            return None, "unsafe_url"
        if url in context.get("attempted_urls", []):
            return None, "repeated_url"
        control = next((entry for entry in context.get("controls", []) if entry.get("destination") and
                        provider_origin(provider) + entry["destination"] == url), None)
        if not control or classify(ControlEvidence.model_validate(control)) != "SAFE_NAVIGATION":
            return None, "unsafe_url"
        command = command | {"element": control["id"], "url": url}
    if command["tool"] in ("click_element", "highlight_element", "navigate_to_url"):
        current = next((entry for entry in context.get("controls", []) if entry["id"] == command["element"]), None)
        if not current or not fresh(context):
            return None, "stale"
        evidence = ControlEvidence.model_validate(current)
        evidence.action_class = classify(evidence)
        if command["tool"] != "highlight_element" and evidence.action_class not in SAFE_ACTIONS:
            return None, "blocked"
        command = command | {"control": evidence.model_dump(), "expectedPath": context["path"]}
    return command, None


def action_signature(run, command):
    context = run["pageContext"] or {}
    control = command.get("control", {})
    return [context.get("fingerprint"), command["tool"],
            control.get("label") or command.get("direction"), command.get("url", control.get("destination"))]


async def observe_after(browser_id, url, command, target):
    result = await operate_browser(browser_id, url, command, target)
    for delay in (0.05, 0.1, 0.2, 0.35):
        if result.get("state") != "stale":
            break
        await asyncio.sleep(delay)
        result = await operate_browser(browser_id, url, command, target)
    return result


def has_cancellation_control(body):
    return any(entry.id.startswith(body.observation_id + ":")
               and classify(entry) == "FINAL_CANCELLATION" and re.search(
                   r"\b(?:subscription|membership|plan|cancellation|renewal|auto[ -]?renew)\b", entry.label, re.I)
               for entry in body.controls)


async def cache_failed(ctx, task, run):
    context = run["pageContext"]
    await invalidate_cached_cancel_url(ctx.db, urlsplit(task["providerUrl"]).hostname, context["cached_route"])
    await save_run(ctx, run, pageContext=context | {"route_status": "fallback", "cached_route": None,
                                                   "controls": [], "observation_id": None})


async def check_cached_route(ctx, task, run, body):
    if (run["pageContext"] or {}).get("route_status") != "checking":
        return body
    context = run["pageContext"]
    cached = context["cached_route"]
    if body.state == "auth" and body.reason not in ("outside_provider", "billing_redirect"):
        return body
    if body.state == "ok" and body.page and body.observation_id and body.page.public_route == cached and has_cancellation_control(body):
        await save_cached_cancel_url(ctx.db, urlsplit(cached).hostname, cached)
        await save_run(ctx, run, pageContext=context | {"route_status": "hit", "cached_route": None,
                                                       "last_saved_route": cached})
        return body
    await cache_failed(ctx, task, run)
    url = task["providerUrl"]
    if cached != url:
        browser, target = run["browserSessionId"], run["browserTargetId"]
        try:
            await operate_browser(browser, url, {"tool": "open_billing"}, target)
        except ApiError as error:
            if error.code != "browser_navigation":
                raise
            return BrowserResult(capability=body.capability, callId=body.callId, state="error")
        result = await observe_after(browser, url, {"id": body.callId, "tool": "observe_page"}, target)
        return BrowserResult.model_validate(result | {"capability": body.capability, "callId": body.callId})
    return body


async def execute_cloud(ctx, task, run, command, capability):
    attempted = command
    url = task["providerUrl"] if attempted["tool"] == "navigate_to_url" else None
    command, denied = browser_command(run, command, url)
    pending = run["pending"]["call"]
    context = run["pageContext"] or {}
    history = context.get("history", [])
    if denied:
        control = next((entry for entry in context.get("controls", []) if entry["id"] == attempted.get("element")), {})
        # Do not persist malformed or potentially sensitive URLs from a tool call.
        signature = action_signature(run, {"control": control, "tool": denied + ":" + attempted["tool"]})
        if history.count(signature) >= 2:
            task = await mark_waiting(ctx, task, run, "MANUAL_ONLY_STEP" if denied == "blocked" else "UNKNOWN_PAGE_STATE")
            return await view(ctx, task, run)
        await save_run(ctx, run, pageContext=context | {"history": [*history[-11:], signature]})
        direct_error = denied in {"unsafe_url", "repeated_url"}
        await answer(ctx, run, pending, {"state": "blocked" if direct_error else denied,
                                       "reason": denied if direct_error else "MANUAL_ONLY_STEP" if denied == "blocked" else "UNKNOWN_PAGE_STATE",
                                       "next": "Use a different observed control." if direct_error else "Observe the page before using another control."})
        return await view(ctx, task, run)
    moves = command["tool"] in ("click_element", "scroll_page", "navigate_to_url")
    signature = action_signature(run, command)
    if moves and history.count(signature) >= 2:
        task = await mark_waiting(ctx, task, run, "NO_CANCELLATION_PATH_FOUND")
        return await view(ctx, task, run)
    browser_id, target, url = run["browserSessionId"], run["browserTargetId"], task["providerUrl"]
    try:
        if moves:
            context = context | {"history": [*history[-11:], signature]}
            if command["tool"] == "navigate_to_url":
                context["attempted_urls"] = [*context.get("attempted_urls", []), command["url"]]
            await save_run(ctx, run, pageContext=context)
        result = await operate_browser(browser_id, url, command, target)
        if moves and result.get("state") == "ok":
            await save_run(ctx, run, pageContext=context | {"controls": []})
            result = await observe_after(browser_id, url, {"id": command["id"], "tool": "observe_page"}, target)
    except ApiError as error:
        if error.code != "browser_closed":
            raise
        task = await finish(ctx, task, run, "failed", BLOCK_MESSAGES["SESSION_EXPIRED"], "unverified")
        await save_run(ctx, run, pageContext=context | {"phase": "verification", "blockedReason": "SESSION_EXPIRED", "controls": []})
        return await view(ctx, task, run)
    body = BrowserResult.model_validate(result | {"capability": capability, "callId": command["id"]})
    return await apply_observation(ctx, task, run, body)


@router.post("/{task_id}/poll")
async def poll(db: Tx, owner: Viewer, task_id: UUID, body: Grant):
    await throttle(f"live-poll:{owner.id}:{task_id}", 60, 60)
    ctx = AgentContext(db, owner)
    task, run = await run_for(ctx, task_id, lock=True)
    if compare_digest(run["capability"], body.capability) and run["expiresAt"] <= now() and task["status"] not in TERMINAL:
        task = await finish(ctx, task, run, "failed", "Task expired without a verified provider receipt.", "unverified")
        return await view(ctx, task, run)
    authorize(run, body.capability)
    if task["status"] not in ("starting", "running", "verifying"):
        return await view(ctx, task, run)
    if run["browserMode"] == "cloud":
        if not run["browserSessionId"]:
            await save_run(ctx, run, browserSessionId=await create_browser())
            return await view(ctx, task, run)
        if not run["browserTargetId"]:
            context = run["pageContext"] or {}
            cached = cacheable_url(context.get("cached_route"), task["providerUrl"])
            try:
                target = await operate_browser(run["browserSessionId"], cached or task["providerUrl"])
            except ApiError as error:
                if not cached or error.code != "browser_navigation":
                    raise
                await cache_failed(ctx, task, run)
                return await view(ctx, task, run)
            await save_run(ctx, run, browserTargetId=target)
            task = await change(ctx, task, "starting", "Opened the in-app browser.")
            return await view(ctx, task, run)
        if (run["pageContext"] or {}).get("route_status") == "checking":
            result = await observe_after(run["browserSessionId"], task["providerUrl"],
                                         {"id": "cache-check", "tool": "observe_page"}, run["browserTargetId"])
            observation = BrowserResult.model_validate(result | {"capability": body.capability, "callId": "cache-check"})
            observation = await check_cached_route(ctx, task, run, observation)
            if observation.state == "auth":
                task = await wait_for_auth(ctx, task, run, observation.reason)
                return await view(ctx, task, run)
            if observation.state == "ok" and observation.page and observation.observation_id:
                task = await record_observation(ctx, task, run, observation)
            else:
                return await view(ctx, await mark_waiting(ctx, task, run, "UNKNOWN_PAGE_STATE"), run)
        if run["pending"] and (command := run["pending"].get("dispatch")):
            return await execute_cloud(ctx, task, run, command, body.capability)
    if run["pending"]:
        return await view(ctx, task, run)
    if not run["sessionId"]:
        objective = (run["pageContext"] or {}).get("objective")
        session_id = await start_h_session(task_id, objective) if objective in ("inspect", "balance") else await start_h_session(task_id)
        await save_run(ctx, run, sessionId=session_id)
        task = await change(ctx, task, "running", "Connected to H Agents.")
        return await view(ctx, task, run)
    status = await h_request("GET", f"sessions/{run['sessionId']}/status")
    if status.get("status") in {"completed", "failed", "interrupted", "timed_out"}:
        if run["browserMode"] == "cloud" and task["status"] != "verifying":
            await save_run(ctx, run, pageContext=(run["pageContext"] or {}) |
                           {"blockedReason": "NO_CANCELLATION_PATH_FOUND", "controls": []})
        task = await finish(ctx, task, run, "failed", "The agent ended without verified cancellation.", "unverified")
        return await view(ctx, task, run)
    calls = [call for call in (status.get("pending_tool_calls") or []) if call["id"] not in run["answered"]]
    if not calls:
        return await view(ctx, task, run)
    call = calls[0]
    name = call["tool_name"]
    command = dispatch(call)
    if name == "report_observed_option":
        args = call.get("args") or {}
        context = run["pageContext"] or {}
        fields = (run["discovery"] or {}).get("fields", {}).copy()
        reported = []
        entries = args.get("fields") if isinstance(args, dict) else []
        for entry in entries[:12] if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            key, quote = entry.get("field"), entry.get("quote")
            if not isinstance(key, str) or key not in FIELDS or not isinstance(quote, str) or quote not in context.get("quotes", []):
                continue
            raw = quote.split(": ", 1)[-1].strip()
            if key == "account_alias" or "[redacted]" in raw:
                continue
            fields[key] = {"raw": raw, "display": raw, "quote": quote, "source_observation": context["observation_id"], "evidence_status": "observed"}
            reported.append(key)
        await save_run(ctx, run, discovery=(run["discovery"] or {}) | {"fields": fields})
        await answer(ctx, run, call, {"recorded": reported})
        return await view(ctx, task, run)
    if name in ("request_user_input", "request_approval") and task["status"] != "verifying":
        args = call.get("args")
        args = args if isinstance(args, dict) else {}
        message = clean(str(args.get("message", ""))) or "Review the provider page."
        selected = None
        if run["browserMode"] == "cloud" or (run["pageContext"] or {}).get("protocol") == 3:
            context = run["pageContext"] or {}
            element = args.get("element")
            controls = [ControlEvidence.model_validate(entry) for entry in context.get("controls", [])] if fresh(context) else []
            approval_classes = {"FINAL_CANCELLATION", "ACCOUNT_MUTATION", "PAYMENT_MUTATION", "UNKNOWN"}
            selected = next((entry for entry in controls if entry.id == element), None)
            if name == "request_user_input" and not selected and isinstance(element, str):
                matches = [entry for entry in controls if entry.label.casefold() == element.strip().casefold()]
                selected = matches[0] if len(matches) == 1 else None
            if name == "request_user_input" and selected and classify(selected) in SAFE_ACTIONS:
                attempt = action_signature(run, {"tool": "click_element", "control": selected.model_dump()})
                if args.get("reason") != "AUTH_REQUIRED" and attempt not in context.get("history", []):
                    if context.get("bridge"):
                        await save_run(ctx, run, pending={"call": call, "dispatch": {
                            "id": call["id"], "tool": "click_element", "element": selected.id}})
                        task = await change(ctx, task, task["status"], "Following the available provider settings link.")
                        return await view(ctx, task, run)
                    await answer(ctx, run, call, {"state": "blocked", "reason": "use_click_element", "element": selected.id})
                    return await view(ctx, task, run)
            if name == "request_approval":
                if element is None:
                    selected = next((entry for entry in controls if classify(entry) == "FINAL_CANCELLATION"), None)
                if not selected or classify(selected) not in approval_classes:
                    await answer(ctx, run, call, {"state": "blocked", "reason": "approval_requires_consequential_control"})
                    return await view(ctx, task, run)
            if run["browserMode"] == "cloud" and selected and (element is not None or name == "request_approval"):
                highlight, _ = browser_command(run, {"id": call["id"], "tool": "highlight_element", "element": selected.id})
                result = await operate_browser(run["browserSessionId"], task["providerUrl"], highlight, run["browserTargetId"])
                if result.get("state") == "auth":
                    await save_run(ctx, run, pending={"call": call})
                    task = await wait_for_auth(ctx, task, run, result.get("reason"))
                    return await view(ctx, task, run)
                if name == "request_approval" and result.get("state") != "ok":
                    await answer(ctx, run, call, {"state": "stale", "reason": "approval_requires_current_control"})
                    return await view(ctx, task, run)
        if name == "request_approval" and (run["pageContext"] or {}).get("objective") == "cancel":
            await db.execute(select(Workspace.c.id).where(Workspace.c.id == owner.id).with_for_update())
            if await billing_busy(ctx, task):
                return await view(ctx, task, run)
        pending = {"call": call}
        if name == "request_approval" and selected and (run["pageContext"] or {}).get("bridge"):
            highlight, _ = browser_command(run, {"id": "approval:" + call["id"][:140], "tool": "highlight_element", "element": selected.id})
            if highlight:
                pending["highlight"] = highlight
        await save_run(ctx, run, pending=pending)
        if name == "request_approval":
            context = run["pageContext"] or {}
            if context.get("objective") == "balance" or (context.get("objective") == "cancel" and context.get("protocol") == 3 and
                    not any(c["action_class"] == "FINAL_CANCELLATION" for c in context.get("controls", []))):
                await answer(ctx, run, call, {"state": "blocked", "reason": "Find the requested cancellation or read-only billing details."})
                return await view(ctx, task, run)
            if urlsplit(task["providerUrl"]).hostname == "play.google.com":
                observed_name = (run["discovery"] or {}).get("fields", {}).get("service_name", {}).get("raw", "")
                if observed_name.casefold() != context.get("target_service", "").casefold() or not observed_name:
                    await answer(ctx, run, call, {"state": "blocked", "reason": "Select the customer's specific subscription at this reseller and observe its service name."})
                    return await view(ctx, task, run)
            option = proposal(run["discovery"], context.get("controls", []))
            if context.get("objective") == "inspect" and not option:
                await answer(ctx, run, call, {"state": "blocked", "reason": "Read complete price, interval, features and conditions before proposing a change."})
                return await view(ctx, task, run)
            await save_run(ctx, run, pageContext=context | {"proposal": option, "prepared": context.get("objective") == "cancel"})
            await db.execute(insert(AgentApproval).values(taskId=task_id, workspaceId=owner.id, actionType=APPROVAL_TYPE,
                                                          proposedAction=message))
            task = await change(ctx, task, "waiting_for_approval", "Review the terms before confirming on the provider website.")
            if run["browserMode"] == "cloud":
                await save_run(ctx, run, pageContext=(run["pageContext"] or {}) |
                               {"phase": "waiting_for_customer", "blockedReason": "MANUAL_ONLY_STEP", "controls": []})
        else:
            reason = args.get("reason")
            if reason not in ("AUTH_REQUIRED", "MANUAL_ONLY_STEP", "NO_CANCELLATION_PATH_FOUND", "UNKNOWN_PAGE_STATE"):
                reason = "MANUAL_ONLY_STEP"
            task = await mark_waiting(ctx, task, run, reason, message,
                                      "AUTHENTICATION_REQUIRED" if reason == "AUTH_REQUIRED" else None)
    elif command and (task["status"] != "verifying" or name in {"verify_cancellation", "observe_page"}):
        if name == "navigate_to_url" and not public_route(command["url"], task["providerUrl"]):
            # Answer immediately. Persisting the pending call would retain an untrusted URL.
            await answer(ctx, run, call, {"state": "blocked", "reason": "unsafe_url"})
            return await view(ctx, task, run)
        if (run["pageContext"] or {}).get("objective") == "balance" and name not in ("observe_page", "scroll_page", "navigate_to_url", "click_element"):
            await answer(ctx, run, call, {"state": "blocked", "reason": "read_only_inspection"})
            return await view(ctx, task, run)
        if run["browserMode"] == "extension" and (run["pageContext"] or {}).get("protocol") == 3 and not (run["pageContext"] or {}).get("bridge"):
            command, denied = browser_command(run, command, task["providerUrl"])
            if denied:
                await answer(ctx, run, call, {"state": denied, "next": "Read the current page and choose a permitted control."})
                return await view(ctx, task, run)
            if name == "navigate_to_url":
                command = command | {"tool": "click_element"}
        await save_run(ctx, run, pending={"call": call, "dispatch": command})
        if run["browserMode"] == "extension" or (name == "observe_page" and not run["pageContext"]):
            task = await change(ctx, task, task["status"], MESSAGES.get(name, "Opening provider billing settings."))
    else:
        await answer(ctx, run, call, {"state": "blocked"})
    return await view(ctx, task, run)


def evidence_outcome(provider_url, evidence):
    origin = origin_for(provider_url)
    # Match only explicitly supported provider wording. Unknown UI is unverified.
    patterns = {
        FIXTURE: {"Membership cancelled": "immediate", "Membership ends on": "scheduled",
                  "Auto-renewal is off": "renewal_disabled"},
        "https://www.amazon.com": {"Your Prime membership has ended": "immediate",
                                  "Your Prime membership will end on": "scheduled",
                                  "Your Prime membership will not renew": "renewal_disabled"},
        "https://www.amazon.co.uk": {"Your Prime membership has ended": "immediate",
                                    "Your Prime membership will end on": "scheduled",
                                    "Your Prime membership will not renew": "renewal_disabled"},
    }
    for line in evidence:
        candidate = line.strip().rstrip(".")
        for phrase, outcome in patterns.get(origin, {}).items():
            if candidate.casefold() == phrase.casefold():
                return outcome, phrase
            if phrase.endswith(" on") and re.fullmatch(re.escape(phrase) + r" [A-Za-z0-9 ,/-]{3,30}", candidate, re.I):
                return outcome, phrase
        if origin and re.fullmatch(
            r"Your subscription (?:will not renew|has been cancel(?:l)?ed)|Your subscription auto-renewal is (?:off|disabled)",
            candidate, re.I,
        ):
            return "renewal_disabled", candidate
    return None


def verified_outcome(task, run, evidence):
    option = (run["pageContext"] or {}).get("proposal") or {}
    if option.get("kind") in ("offer", "downgrade"):
        is_offer = option["kind"] == "offer"
        receipt = ("Offer applied: " if is_offer else "Downgrade scheduled to ") + option["tier"]
        return ("offer_accepted" if is_offer else "downgrade_scheduled", receipt) if any(s.strip().rstrip(".") == receipt for s in evidence) else None
    return evidence_outcome(task["providerUrl"], evidence)


async def prepare_observed_review(ctx, task, run, body):
    context = run["pageContext"] or {}
    objective = context.get("objective")
    if not context.get("bridge") or objective not in ("cancel", "inspect") or task["status"] != "running":
        return task
    if urlsplit(task["providerUrl"]).hostname == "play.google.com":
        observed = (run["discovery"] or {}).get("fields", {}).get("service_name", {}).get("raw", "")
        if not observed or observed.casefold() != context.get("target_service", "").casefold():
            return task
    option = proposal(run["discovery"], context.get("controls", []))
    if objective == "inspect" and (not option or option["kind"] == "offer"):
        return task
    if objective == "cancel" and option and option["kind"] != "cancel":
        option = None
    expected = r"confirm (?:subscription |membership )?cancellation|confirm cancel(?: subscription| membership)?"
    if objective == "inspect" and option["kind"] == "downgrade":
        expected = r"confirm downgrade(?: to .+)?"
    selected = next((control for control in body.controls if
                     re.fullmatch(expected, control.label, re.I) and
                     classify(control) in ("FINAL_CANCELLATION", "ACCOUNT_MUTATION")), None)
    if not selected:
        return task
    if objective == "cancel":
        await ctx.db.execute(select(Workspace.c.id).where(Workspace.c.id == ctx.owner.id).with_for_update())
        if await billing_busy(ctx, task):
            return task
    await release_agent(run)
    call = {"id": "local-review:" + token_hex(12), "tool_name": "request_approval"}
    highlight, _ = browser_command(run, {"id": "approval:" + call["id"], "tool": "highlight_element", "element": selected.id})
    await save_run(ctx, run, pending={"call": call, "local": True, "highlight": highlight},
                   pageContext=context | {"proposal": option, "prepared": objective == "cancel"})
    message = "Review the provider’s current terms and confirm in the provider tab."
    await ctx.db.execute(insert(AgentApproval).values(taskId=task["id"], workspaceId=ctx.owner.id,
                         actionType=APPROVAL_TYPE, proposedAction=message))
    return await change(ctx, task, "waiting_for_approval", "Found the provider’s final review action.")


async def verify(ctx, task, run, evidence):
    matched = verified_outcome(task, run, evidence)
    if not matched:
        return None
    outcome, phrase = matched
    at = now()
    if outcome in ("downgrade_scheduled", "offer_accepted"):
        await ctx.db.execute(insert(CancellationConfirmation).values(taskId=task["id"], workspaceId=ctx.owner.id,
            subscriptionId=task["subscriptionId"], verifiedAt=at,
            evidenceMetadata={"simulated": False, "outcome": outcome, "matched": phrase, "terms": run["pageContext"].get("proposal")}))
        return await finish(ctx, task, run, "completed", "Provider confirmed the offer." if outcome == "offer_accepted" else "Provider confirmed the scheduled downgrade.", outcome)
    values = {"autoRenew": False, "updatedAt": at}
    if outcome == "immediate":
        values.update(status="cancelled", cancelledAt=at)
    if not task["subscriptionId"]:
        await ctx.db.execute(insert(CancellationConfirmation).values(taskId=task["id"], workspaceId=ctx.owner.id,
            verifiedAt=at, evidenceMetadata={"simulated": False, "outcome": outcome, "matched": phrase}))
        return await finish(ctx, task, run, "completed", "Verified the provider confirmation.", outcome)
    saved = await get_subscription(ctx.db, ctx.owner, task["subscriptionId"])
    original = (run["pageContext"] or {}).get("source_website", task["providerUrl"])
    if provider_destination(saved["websiteUrl"] or "") != provider_destination(original or ""):
        raise ApiError(409, "subscription_changed", "The subscription website changed during this task. Review the provider directly.")
    item = (await ctx.db.execute(update(Subscription).where(*plan_filter(ctx.owner),
            Subscription.c.id == task["subscriptionId"], Subscription.c.status == "active",
            Subscription.c.websiteUrl == saved["websiteUrl"]).values(**values).returning(Subscription))).mappings().one_or_none()
    if item is None:
        raise ApiError(409, "subscription_changed", "The subscription changed during this task. Review the provider directly.")
    await revision(ctx.db, item, at)
    await ctx.db.execute(insert(CancellationConfirmation).values(
        taskId=task["id"], workspaceId=ctx.owner.id, subscriptionId=item["id"], verifiedAt=at,
        evidenceMetadata={"simulated": False, "outcome": outcome, "providerOrigin": origin_for(task["providerUrl"]), "matched": phrase},
    ))
    message = {"immediate": "Provider confirmed cancellation.", "scheduled": "Provider confirmed cancellation at the end of the term.",
               "renewal_disabled": "Provider confirmed auto-renewal is disabled."}[outcome]
    return await finish(ctx, task, run, "completed", message, outcome)


@router.post("/{task_id}/result")
async def result(db: Tx, owner: Viewer, task_id: UUID, body: BrowserResult):
    await throttle(f"live-result:{owner.id}:{task_id}", 60, 60)
    ctx = AgentContext(db, owner)
    task, run = await run_for(ctx, task_id, lock=True)
    authorize(run, body.capability)
    if run["browserMode"] != "extension" or (run["pageContext"] or {}).get("bridge"):
        raise ApiError(409, "browser_mode", "This task receives observations through its paired browser.")
    return await apply_observation(ctx, task, run, body)


async def apply_observation(ctx, task, run, body):
    pending = run["pending"]
    if body.callId in run["answered"] or any(body.callId == "fallback-" + str(call)[:100] for call in run["answered"]):
        return await view(ctx, task, run)
    if not pending or body.callId != (pending.get("dispatch") or pending["call"])["id"] or task["status"] not in ("running", "verifying"):
        raise ApiError(409, "stale_call", "The browser action is no longer authorized.")
    if body.state == "auth":
        task = await wait_for_auth(ctx, task, run, body.reason)
        return await view(ctx, task, run)
    if run["browserMode"] == "cloud" and body.state in ("stale", "error") and pending["call"]["tool_name"] in ("observe_page", "verify_cancellation"):
        task = await mark_waiting(ctx, task, run, "UNKNOWN_PAGE_STATE")
        return await view(ctx, task, run)
    if body.page and body.page.origin != origin_for(task["providerUrl"]):
        raise ApiError(409, "wrong_origin", "Return to the authorised provider.")
    if body.page and body.observation_id and body.state == "ok":
        context = run["pageContext"] or {}
        if run["browserMode"] == "extension" and context.get("protocol") != 3:
            context = context | {"protocol": 3}
            await save_run(ctx, run, pageContext=context)
        if run["browserMode"] == "extension" and context.get("route_status") == "checking":
            cached = context.get("cached_route")
            if body.page.public_route == cached and has_cancellation_control(body):
                await save_run(ctx, run, pageContext=context | {"cached_route": None, "route_status": "hit"})
            elif cached:
                await cache_failed(ctx, task, run)
                await save_run(ctx, run, pending=pending | {"dispatch": {"id": "fallback-" + body.callId[:100], "tool": "open_billing"}})
                return await view(ctx, task, run)
        task = await record_observation(ctx, task, run, body, pending["call"]["tool_name"])
        context = run["pageContext"] or {}
        if context.get("objective") == "balance" and {"price", "billing_frequency", "currency"} <= (run["discovery"] or {}).get("fields", {}).keys():
            await answer(ctx, run, pending["call"], {"state": "observed", "instruction": "The read-only inspection is complete."})
            await release_agent(run)
            await save_run(ctx, run, outcome="inspected")
            task = await change(ctx, task, "completed", "Read the current billing price and interval.")
            if run["browserSessionId"]:
                await release_browser(run["browserSessionId"])
            return await view(ctx, task, run)
        if task["status"] == "running" and evidence_outcome(task["providerUrl"], body.evidence):
            await answer(ctx, run, pending["call"], {"state": "already_inactive"})
            task = await finish(ctx, task, run, "completed", "Provider already shows renewal stopped.", "already_inactive")
            return await view(ctx, task, run)
        if task["status"] == "waiting_for_login":
            return await view(ctx, task, run)
    confirmed = (task["status"] == "verifying" and body.state == "ok" and
                 pending["call"]["tool_name"] in ("observe_page", "verify_cancellation") and
                 verified_outcome(task, run, body.evidence))
    await answer(ctx, run, pending["call"], body.observation() | {"verified": bool(confirmed)})
    if confirmed:
        task = await verify(ctx, task, run, body.evidence)
    elif pending.get("local") and task["status"] == "verifying":
        task = await finish(ctx, task, run, "failed", "The provider did not show a clear confirmation.", "unverified")
    elif body.state == "ok" and body.observation_id:
        task = await prepare_observed_review(ctx, task, run, body)
    return await view(ctx, task, run)


def subscription_context(body):
    fields = discover(body.facts, body.observation_id, origin=body.page.origin, offers=[])["fields"]
    return bool(body.evidence or {"next_renewal", "auto_renew", "subscription_status"} & fields.keys())


def account_context(body):
    return body.page.account_visible or subscription_context(body)


async def record_observation(ctx, task, run, body, action=None, *, resumed=False):
    context = run["pageContext"] or {}
    body.controls = [entry for entry in body.controls if entry.id.startswith(body.observation_id + ":")]
    for entry in body.controls:
        entry.action_class = classify(entry)
    body.facts = [FieldEvidence(label=clean(item.label), value=clean(item.value)) for item in body.facts]
    body.offers = [clean(line) for line in body.offers]
    observed = discover(body.facts, body.observation_id, origin=body.page.origin, offers=body.offers)
    if account_context(body):
        body.page.navigation_state = "AUTHENTICATED"
    if (body.page.public_route and body.page.public_route != context.get("last_saved_route")
            and has_cancellation_control(body) and task["status"] != "verifying"):
        cached = cacheable_url(body.page.public_route, task["providerUrl"])
        if cached:
            await save_cached_cancel_url(ctx.db, urlsplit(cached).hostname, cached)
            context = context | {"last_saved_route": cached}
    digest = fingerprint(body.page, body.lines, body.controls, body.facts)
    repeats = context.get("repeats", 0) + 1 if context.get("fingerprint") == digest and not resumed else 0
    if repeats >= 5:
        return await mark_waiting(ctx, task, run, "NO_CANCELLATION_PATH_FOUND")
    prior = run["discovery"] or {}
    merged = prior.get("fields", {}) | observed["fields"]
    if "price" in observed["fields"] and "currency" not in observed["fields"]:
        merged.pop("currency", None)
    offers = {entry["raw"]: entry for entry in prior.get("retention_offers", []) + observed["retention_offers"]}
    discovery = observed | {"fields": merged, "retention_offers": list(offers.values())[-5:]}
    if task["status"] == "verifying":
        phase = "verification"
    elif any(control.action_class == "FINAL_CANCELLATION" for control in body.controls):
        phase = "checking_cancellation"
    else:
        phase = "subscription_found" if merged else "finding_subscription"
    await save_run(ctx, run, pageContext=context | {
        "phase": phase, "path": body.page.path, "fingerprint": digest, "repeats": repeats, "blockedReason": None,
        "at": datetime.now(UTC).isoformat(), "observation_id": body.observation_id,
        "quotes": [clean(s) for s in body.lines],
        "controls": [entry.model_dump() for entry in body.controls],
        "history": [] if resumed else context.get("history", []), "navigation_state": body.page.navigation_state,
    }, discovery=discovery)
    if merged and not prior.get("fields"):
        task = await change(ctx, task, task["status"], "Subscription details found on the provider page.")
    elif phase != context.get("phase"):
        task = await change(ctx, task, task["status"], {
            "verification": "Checking the provider’s confirmation.",
            "checking_cancellation": "Cancellation controls found. Reviewing the available options.",
            "subscription_found": "Read subscription details from the provider.",
            "finding_subscription": "Finding the subscription settings.",
        }[phase])
    elif action in ("click_element", "navigate_to_url") and digest != context.get("fingerprint"):
        task = await change(ctx, task, task["status"], "Opened a control and read the updated provider page.")
    return task


async def check_ready(task, run, grant):
    browser_id, target_id = run["browserSessionId"], run["browserTargetId"]
    if not browser_id or not target_id:
        raise ApiError(409, "browser_not_ready", "The in-app browser is still opening.")
    url = task["providerUrl"]
    probe = {"id": "ready-check", "tool": "observe_page"}
    result = await observe_after(browser_id, url, probe, target_id)
    context = run["pageContext"] or {}
    require_account = context.get("blockedReason") == "AUTH_REQUIRED"
    pending = run["pending"]
    metadata = {"capability": grant, "callId": pending["call"]["id"] if pending else probe["id"]}
    observation = BrowserResult.model_validate(result | metadata)
    same_origin_home = (observation.state == "ok" and require_account and observation.page
                        and observation.page.public_route != public_route(url, url) and not subscription_context(observation))
    if result.get("reason") == "billing_redirect" or same_origin_home:
        await operate_browser(browser_id, url, {"tool": "open_billing"}, target_id)
        result = await observe_after(browser_id, url, probe, target_id)
    if result.get("reason") == "billing_redirect":
        raise ApiError(409, "billing_origin_changed", "The saved website still redirects to another provider origin. If it is the billing site, save its exact HTTPS billing URL and start a new cancellation.")
    if result.get("reason") == "outside_provider":
        raise ApiError(409, "outside_provider", "This tab is still outside the provider’s billing site. Finish signing in, then select Return to billing.")
    if result.get("state") == "auth":
        raise ApiError(409, "sign_in_pending", "The provider still shows sign-in or a security check. Finish it in the live browser before resuming.")
    if result.get("state") != "ok":
        raise ApiError(409, "page_not_ready", "The billing page is still loading. Wait for it to open, then try again.")
    observation = BrowserResult.model_validate(result | metadata)
    if not observation.page or not observation.observation_id or observation.page.origin != provider_origin(url):
        raise ApiError(409, "page_not_ready", "The provider page has not returned a fresh observation yet.")
    if require_account and not account_context(observation):
        raise ApiError(409, "sign_in_pending", "Open the signed-in subscription page in the live browser before continuing.")
    return observation


class Review(Grant):
    observation: BrowserResult | None = None
    terms: str = Field(max_length=64)


def terms_key(option):
    import hashlib
    import json
    values = {k: v for k, v in (option or {}).items() if k not in ("evidence", "offers")}
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


async def billing_busy(ctx, task):
    other = (await ctx.db.execute(select(LiveBrowserRun.c.pageContext, CancellationTask.c.providerUrl)
        .join(CancellationTask, CancellationTask.c.id == LiveBrowserRun.c.taskId)
        .where(LiveBrowserRun.c.workspaceId == ctx.owner.id, LiveBrowserRun.c.taskId != task["id"],
               LiveBrowserRun.c.expiresAt > now(), CancellationTask.c.status.not_in(TERMINAL)))).all()
    return any((context or {}).get("prepared") and origin_for(url) == origin_for(task["providerUrl"]) for context, url in other)


@router.post("/{task_id}/prepare")
async def prepare(db: Tx, owner: Viewer, task_id: UUID, body: Review):
    ctx = AgentContext(db, owner)
    task, run = await run_for(ctx, task_id, lock=True)
    authorize(run, body.capability)
    if task["status"] != "waiting_for_approval":
        raise ApiError(409, "stale_review", "Request a current provider review.")
    await db.execute(select(Workspace.c.id).where(Workspace.c.id == owner.id).with_for_update())
    if await billing_busy(ctx, task):
        raise ApiError(409, "account_busy", "Finish the current change at this billing provider first.")
    context = run["pageContext"] or {}
    observation = body.observation
    if binding := context.get("bridge"):
        proof = context.get("review_probe") or {}
        if proof.get("until", 0) < time.time() or proof.get("socket") != binding.get("socket"):
            raise ApiError(409, "review_missing", "Open the paired provider tab and review the current terms.")
        observation = BrowserResult.model_validate(proof["result"] | {"capability": body.capability, "callId": "review"})
        context = context | {"review_probe": None}
    if run["browserMode"] == "cloud":
        result = await observe_after(run["browserSessionId"], task["providerUrl"], {"tool": "observe_page"}, run["browserTargetId"])
        observation = BrowserResult.model_validate(result | {"capability": body.capability, "callId": "review"})
    if not observation or observation.state != "ok" or not observation.page or not observation.observation_id or observation.page.origin != origin_for(task["providerUrl"]):
        raise ApiError(409, "review_missing", "Return to the provider review screen.")
    # Require a fresh set of terms at review. Merging older fields can hide a changed commitment.
    for entry in observation.controls:
        entry.action_class = classify(entry)
    discovery = discover(observation.facts, observation.observation_id, origin=observation.page.origin, offers=observation.offers)
    for key, previous in (run["discovery"] or {}).get("fields", {}).items():
        if key not in discovery["fields"] and previous.get("quote") in observation.lines:
            discovery["fields"][key] = previous | {"source_observation": observation.observation_id}
    option = proposal(discovery, [e.model_dump() for e in observation.controls])
    if not option:
        await save_run(ctx, run, pageContext=context | {"prepared": False, "proposal": None, "blockedReason":"TERMS_CHANGED"})
        task = await change(ctx, task, "waiting_for_login", "The provider no longer shows the proposed terms. Return to billing to inspect again.", pausedFrom="running")
        await ctx.db.execute(AgentApproval.delete().where(*approval_scope(ctx, task_id), AgentApproval.c.decision == "pending"))
        return await view(ctx, task, run)
    prepared = body.terms == terms_key(option)
    await save_run(ctx, run, pageContext=context | {"proposal": option, "prepared": prepared})
    return await view(ctx, task, run)


@router.post("/{task_id}/control")
async def control(db: Tx, owner: Viewer, task_id: UUID, body: Control):
    await throttle(f"live-control:{owner.id}", 40, 60)
    ctx = AgentContext(db, owner)
    task, run = await run_for(ctx, task_id, lock=True)
    if not compare_digest(run["capability"], body.capability):
        raise missing("Live cancellation")
    status, action = task["status"], body.action
    pending = run["pending"]
    if action == "stop":
        task = await stop(ctx, task, run)
    else:
        authorize(run, body.capability)
        if action in ("pause", "take_control") and status in ("running", "verifying"):
            task = await change(ctx, task, "paused", "Browser controls paused. You can use the provider tab manually.", pausedFrom=status)
        elif action == "resume" and status == "paused":
            if run["browserMode"] == "cloud" or (run["pageContext"] or {}).get("bridge"):
                await save_run(ctx, run, pageContext=(run["pageContext"] or {}) | {"controls": [], "history": [], "repeats": 0})
            task = await change(ctx, task, task["pausedFrom"] or "running", "Resumed browser controls.", pausedFrom=None)
        elif action == "open_billing" and status == "waiting_for_login" and run["browserMode"] == "cloud":
            if not run["browserSessionId"] or not run["browserTargetId"]:
                raise ApiError(409, "browser_not_ready", "The in-app browser is still opening.")
            if (run["pageContext"] or {}).get("navigation_state") == "AUTHENTICATION_IN_PROGRESS":
                raise ApiError(409, "sign_in_pending", "Finish the provider sign-in in the live browser before returning to billing.")
            await operate_browser(run["browserSessionId"], task["providerUrl"], {"tool": "open_billing"}, run["browserTargetId"])
            task = await change(ctx, task, status, "Returned to the provider’s billing page. Check the page before resuming.")
        elif action == "ready" and status == "waiting_for_login":
            try:
                context = run["pageContext"] or {}
                observation = await check_ready(task, run, body.capability) if run["browserMode"] == "cloud" else None
                if binding := context.get("bridge"):
                    proof = context.get("ready_probe") or {}
                    if proof.get("until", 0) < time.time() or proof.get("socket") != binding.get("socket"):
                        raise ApiError(409, "sign_in_pending", "Finish the provider step in the paired tab.")
                    call_id = (pending.get("dispatch") or pending["call"])["id"] if pending else "ready"
                    observation = BrowserResult.model_validate(proof["result"] | {"capability": body.capability, "callId": call_id})
                    await save_run(ctx, run, pageContext=context | {"ready_probe": None})
                if observation:
                    if run["browserMode"] == "cloud":
                        observation = await check_cached_route(ctx, task, run, observation)
                    if observation.state == "auth":
                        return await view(ctx, await wait_for_auth(ctx, task, run, observation.reason), run)
                    if observation.state != "ok" or not observation.page or not observation.observation_id:
                        return await view(ctx, await mark_waiting(ctx, task, run, "UNKNOWN_PAGE_STATE"), run)
                    if ((run["pageContext"] or {}).get("blockedReason") == "AUTH_REQUIRED"
                            and not account_context(observation)):
                        return await view(ctx, await wait_for_auth(ctx, task, run, None), run)
            except ApiError as error:
                if error.code != "browser_closed":
                    raise
                task = await finish(ctx, task, run, "failed", BLOCK_MESSAGES["SESSION_EXPIRED"], "unverified")
                await save_run(ctx, run, pageContext=(run["pageContext"] or {}) |
                               {"blockedReason": "SESSION_EXPIRED", "controls": []})
                return await view(ctx, task, run)
            message = "Provider page checked. Continuing toward the cancellation controls." if observation else "Customer is ready. Reading the page again."
            task = await change(ctx, task, task["pausedFrom"] or "running", message, pausedFrom=None)
            if observation and observation.page and observation.observation_id:
                # Clear pre-handoff controls, fingerprints and repeated-action counters.
                if pending and pending["call"]["tool_name"] in ("observe_page", "verify_cancellation"):
                    await save_run(ctx, run, pageContext=(run["pageContext"] or {}) |
                                   {"controls": [], "history": [], "repeats": 0, "fingerprint": None})
                else:
                    task = await record_observation(ctx, task, run, observation, resumed=True)
            if pending:
                if observation and pending["call"]["tool_name"] in ("observe_page", "verify_cancellation"):
                    return await apply_observation(ctx, task, run, observation)
                response = {"state": "ready", "observation": observation.observation()} if observation else {"state": "ready", "observe_again": True}
                await answer(ctx, run, pending["call"], response)
        elif action == "approve" and status == "waiting_for_approval" and pending:
            if (run["pageContext"] or {}).get("objective") == "inspect" and not run["pageContext"].get("prepared"):
                raise ApiError(409, "review_required", "Review the latest provider terms first.")
            approval = (await db.execute(update(AgentApproval).where(*approval_scope(ctx, task_id),
                AgentApproval.c.id == body.approvalId, AgentApproval.c.decision == "pending")
                .values(decision="approved", decidedAt=now()).returning(AgentApproval.c.id))).scalar_one_or_none()
            if approval is None:
                raise ApiError(409, "stale_approval", "This approval is no longer pending.")
            if pending.get("local"):
                verification = {"id": "local-verify:" + token_hex(12), "tool": "verify_cancellation"}
                await save_run(ctx, run, pending={"call": {"id": verification["id"], "tool_name": "verify_cancellation"},
                                                "local": True, "dispatch": verification})
            else:
                await answer(ctx, run, pending["call"], {"state": "customer_clicked", "instruction": "Call verify_cancellation now."})
            if run["browserMode"] == "cloud":
                await save_run(ctx, run, pageContext=(run["pageContext"] or {}) | {"phase": "verification", "blockedReason": None, "controls": []})
            task = await change(ctx, task, "verifying", "Checking the provider after your manual confirmation.")
        else:
            raise ApiError(409, "invalid_transition", "This control is unavailable for the current task.")
    return await view(ctx, task, run)

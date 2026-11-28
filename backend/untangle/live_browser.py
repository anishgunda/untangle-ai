"""Authenticated coordination for a single customer-controlled provider tab."""
import asyncio
import re
from datetime import UTC, datetime, timedelta
from secrets import compare_digest, token_hex
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from .agent import APPROVAL_TYPE, TERMINAL, AgentContext, active_task, approval_scope, owned_task, task_scope, task_view
from .cloud_browser import create_browser, operate_browser, preview_url, provider_origin, release_browser
from .browser_observation import ControlEvidence, FieldEvidence, Page, SAFE_ACTIONS, classify, discover, fingerprint, fresh
from .config import settings
from .db import session
from .errors import ApiError, missing
from .h_agents import h_request, start_h_session
from .models import AgentApproval, AgentEvent, CancellationConfirmation, CancellationTask, LiveBrowserRun, Subscription
from .provider_routes import cacheable_url, get_cached_cancel_url, invalidate_cached_cancel_url, public_route, save_cached_cancel_url, scoped_url
from .records import audit, get_subscription, plan_filter, revision
from .schemas import Envelope, Input
from .security import Owner, iso, now, owner_for, throttle

router = APIRouter(prefix="/api/v1/live-cancellations")
Tx = Annotated[AsyncSession, Depends(session, scope="function")]
MESSAGES = {
    "observe_page": "Reading the provider page.", "click_element": "Following a membership link.",
    "highlight_element": "Highlighting a control on the provider page.", "scroll_page": "Reading more of the provider page.",
    "navigate_to_url": "Opening a provider billing link.",
    "verify_cancellation": "Checking the provider for confirmation.",
}
SAFE_DATE = r"\b(?:19|20)\d{2}-\d{2}-\d{2}\b"
SENSITIVE = re.compile(SAFE_DATE + r"|[^\s@]+@[^\s@]+|(?:\d[ .()-]?){7,}|https?://\S+|\b(?:password|passcode|token|otp|secret)\s*[:=]\s*\S+", re.I)
FIXTURE = "http://127.0.0.1:4173"
GRAMMARLY = "https://account.grammarly.com/subscription"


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
    if origin.lower() == "https://gemini.google.com":
        return "https://one.google.com/settings"
    if origin.lower() in ("https://grammarly.com", "https://www.grammarly.com", "https://app.grammarly.com"):
        return GRAMMARLY
    if origin.lower() in {"https://amazon.com", "https://www.amazon.com", "https://amazon.co.uk", "https://www.amazon.co.uk"}:
        host = "www." + parsed.hostname.removeprefix("www.")
        path = parsed.path.rstrip("/")
        if path in {"", "/prime", "/gp/primecentral"}:
            path = "/gp/subs/primeclub/account/homepage.html"
        return f"https://{host}{path}"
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
    subscriptionId: UUID
    pairing: PairIdentity | None = None


class LiveAvailability(Input):
    available: bool
    providerUrl: str | None
    message: str | None
    task: dict | None
    browserMode: Literal["extension", "cloud"]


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
    payload.update(providerUrl=task["providerUrl"], capability=run["capability"], expiresAt=iso(run["expiresAt"]),
                   outcome=run["outcome"], command=None, browserMode=run["browserMode"],
                   browserReady=bool(run["browserTargetId"]) and task["status"] not in TERMINAL,
                   discovery=run["discovery"], phase=context.get("phase"), blockedReason=context.get("blockedReason"),
                   cache_hit=context.get("route_status") == "hit", route_status=context.get("route_status", "miss"),
                   navigation_state=context.get("navigation_state"))
    payload["paired"] = bool(context.get("bridge"))
    payload["batched"] = bool(context.get("batch"))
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
    item = await get_subscription(ctx.db, ctx.owner, task["subscriptionId"])
    activity = {"completed": "completed", "failed": "failed", "cancelled": "exited"}[status]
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
                     "browserMode": "extension"}}


def browser_mode(destination):
    return "cloud" if settings().cloud_browser_ready and destination and destination.startswith("https://") else "extension"


@router.post("")
async def start(db: Tx, owner: Viewer, body: Start):
    await throttle(f"live-start:{owner.id}", 10, 60)
    return await create_task(db, owner, body)


async def create_task(db, owner, body, batch=None):
    ctx = AgentContext(db, owner)
    # Serialize task creation against another live start for this subscription.
    await db.execute(select(Subscription.c.id).where(*plan_filter(owner), Subscription.c.id == body.subscriptionId).with_for_update())
    item = await get_subscription(db, owner, body.subscriptionId)
    if batch:
        prior = await db.scalar(select(LiveBrowserRun.c.taskId).where(
            LiveBrowserRun.c.workspaceId == owner.id, LiveBrowserRun.c.subscriptionId == body.subscriptionId,
            LiveBrowserRun.c.pageContext["batch"].astext == batch))
        if prior:
            return await view(ctx, *(await run_for(ctx, prior)))
    url = item["websiteUrl"] or ""
    destination = provider_destination(url)
    if message := unavailable_message(url, destination):
        raise ApiError(409, "provider_unavailable", message)
    if item["status"] != "active" or not item["autoRenew"]:
        raise ApiError(409, "already_cancelled", "This subscription is cancelled or already has renewal disabled.")
    mode = "extension" if body.pairing else browser_mode(destination)
    if mode == "extension" and not body.pairing:
        raise ApiError(409, "pair_required", "Pair the Untangle extension to start this task.")
    if body.pairing and origin_for(destination) != FIXTURE and not scoped_url(origin_for(destination) + "/", destination):
        raise ApiError(400, "invalid_origin", "Choose a public HTTPS provider website.")
    existing = await active_task(ctx, item["id"])
    if existing:
        task, run = await run_for(ctx, existing, lock=True)
        context = run["pageContext"] or {}
        bridge = context.get("bridge")
        same_extension = bool(body.pairing and bridge and
                              all(bridge.get(key) == value for key, value in body.pairing.model_dump().items()))
        if batch and run["expiresAt"] > now():
            if not same_extension:
                raise ApiError(409, "active_cancellation", "An existing cancellation is using another browser. Finish it before starting this batch.")
            if not context.get("batch"):
                await save_run(ctx, run, pageContext=context | {"batch": batch})
            return await view(ctx, task, run)
        if not body.pairing or (same_extension and run["expiresAt"] > now()):
            return await view(ctx, task, run)
        await stop(ctx, task, run)
    at = now()
    domain = urlsplit(destination).hostname
    cached = await get_cached_cancel_url(db, domain) if mode == "cloud" and scoped_url(destination, destination) else None
    task = (await db.execute(insert(CancellationTask).values(
        workspaceId=owner.id, subscriptionId=item["id"], providerUrl=destination, mode="live", status="created" if batch else "starting",
        scenario="standard", stage="account", startedAt=at, updatedAt=at,
    ).returning(CancellationTask))).mappings().one()
    run = (await db.execute(insert(LiveBrowserRun).values(
        taskId=task["id"], workspaceId=owner.id, subscriptionId=item["id"], capability=token_hex(32),
        expiresAt=at + (timedelta(hours=24) if batch else timedelta(minutes=15)), browserMode=mode,
        pageContext=({"bridge": body.pairing.model_dump()} | ({"batch": batch} if batch else {}))
        if body.pairing else {"route_status": "checking", "cached_route": cached} if cached else None,
    ).returning(LiveBrowserRun))).mappings().one()
    await audit(db, item, "attempt", "Started a live cancellation")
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
    await h_request("POST", f"sessions/{run['sessionId']}/tool_results",
                    {"kind": "tool_result", "tool_req": call, "result": result})
    await save_run(ctx, run, pending=None, answered=[*run["answered"], call["id"]])


BLOCK_MESSAGES = {
    "AUTH_REQUIRED": "Complete sign-in or the security check in the live browser.",
    "UNSAFE_EXTERNAL_PAGE": "The browser left the provider. Return to billing when it is safe to do so.",
    "NO_CANCELLATION_PATH_FOUND": "The agent did not find a new route. Open the subscription or cancellation settings in the live browser.",
    "REVIEW_DESTINATION": "Review the next step in the provider pane before continuing.",
    "MANUAL_ONLY_STEP": "Check the membership settings in the provider pane, then continue.",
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
    context.update(ready_probe=None, phase="waiting_for_customer", blockedReason=reason, controls=[])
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


async def h_slot_available(db):
    # All starts use the same PostgreSQL lock across API workers.
    if not await db.scalar(text("SELECT pg_try_advisory_xact_lock(487195628)")):
        return False
    active = await db.scalar(select(func.count()).select_from(LiveBrowserRun.join(CancellationTask)).where(
        LiveBrowserRun.c.sessionId.is_not(None), LiveBrowserRun.c.expiresAt > now(),
        CancellationTask.c.status.not_in(TERMINAL)))
    return active < min(3, settings().hai_concurrency)


@router.post("/{task_id}/poll")
async def poll(db: Tx, owner: Viewer, task_id: UUID, body: Grant):
    await throttle(f"live-poll:{owner.id}:{task_id}", 42, 60)
    ctx = AgentContext(db, owner)
    task, run = await run_for(ctx, task_id, lock=True)
    authorize(run, body.capability)
    context = run["pageContext"] or {}
    if task["status"] == "created" and context.get("batch"):
        if not (context.get("bridge") or {}).get("socket"):
            return await view(ctx, task, run)
    elif task["status"] not in ("starting", "running", "verifying"):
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
        if not await h_slot_available(db):
            return await view(ctx, task, run)
        try:
            session_id = await start_h_session(task_id)
        except ApiError as error:
            if error.code == "h_limit" and context.get("batch"):
                return await view(ctx, task, run)
            raise
        await save_run(ctx, run, sessionId=session_id,
                       **({"expiresAt": now() + timedelta(minutes=15)} if context.get("batch") else {}))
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
    context = run["pageContext"] or {}
    if name == "lookup_cancellation_route":
        route = None
        if context.get("bridge") and not context.get("cache_checked") and task["status"] == "running":
            provider = task["providerUrl"]
            route = await get_cached_cancel_url(db, urlsplit(provider).hostname) if scoped_url(provider, provider) else None
            if route == provider:
                route = None
            await save_run(ctx, run, pageContext=context | {"cache_checked": True, "cache_suggestion": route})
        await answer(ctx, run, call, {"state": "found", "url": route} if route else {"state": "miss"})
        return await view(ctx, task, run)
    if (name == "navigate_to_url" and command and task["status"] == "running" and context.get("bridge")
            and command["url"] == context.get("cache_suggestion") and cacheable_url(command["url"], task["providerUrl"])):
        await save_run(ctx, run, pageContext=context | {"cache_suggestion": None, "route_status": "checking"},
                       pending={"call": call, "dispatch": command | {"tool": "open_cached_route"}})
        return await view(ctx, task, run)
    if name in ("request_user_input", "request_approval") and task["status"] != "verifying":
        args = call.get("args")
        args = args if isinstance(args, dict) else {}
        message = clean(str(args.get("message", ""))) or "Review the provider page."
        if run["browserMode"] == "cloud" or (run["pageContext"] or {}).get("bridge"):
            context = run["pageContext"] or {}
            element = args.get("element")
            controls = [ControlEvidence.model_validate(entry) for entry in context.get("controls", [])] if fresh(context) else []
            approval_classes = {"FINAL_CANCELLATION", "ACCOUNT_MUTATION", "PAYMENT_MUTATION", "UNKNOWN"}
            selected = next((entry for entry in controls if entry.id == element), None)
            if name == "request_user_input" and args.get("reason") != "AUTH_REQUIRED":
                candidates = [selected] if selected else [control for control in controls if re.fullmatch(
                    r"(?:open (?:profile|account) menu|settings|billing|manage (?:my |your )?(?:subscription|membership))",
                    control.label, re.I)]
                for candidate in candidates:
                    if classify(candidate) not in SAFE_ACTIONS:
                        continue
                    attempt = action_signature(run, {"tool": "click_element", "control": candidate.model_dump()})
                    if attempt in context.get("history", []) or context.get("suggested_page") == context.get("fingerprint"):
                        continue
                    await save_run(ctx, run, pageContext=context | {"suggested_page": context["fingerprint"]})
                    await answer(ctx, run, call, {"state": "blocked", "reason": "use_click_element", "element": candidate.id})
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
        pending = {"call": call}
        if name == "request_approval" and (run["pageContext"] or {}).get("bridge") and selected:
            highlight, _ = browser_command(run, {"id": "approval:" + call["id"], "tool": "highlight_element", "element": selected.id})
            if highlight:
                pending["highlight"] = highlight
        await save_run(ctx, run, pending=pending)
        if name == "request_approval":
            await db.execute(insert(AgentApproval).values(taskId=task_id, workspaceId=owner.id, actionType=APPROVAL_TYPE,
                                                          proposedAction=message))
            task = await change(ctx, task, "waiting_for_approval", "Review the terms before confirming on the provider website.")
            if run["browserMode"] == "cloud":
                await save_run(ctx, run, pageContext=(run["pageContext"] or {}) |
                               {"phase": "waiting_for_customer", "blockedReason": "MANUAL_ONLY_STEP", "controls": []})
        else:
            reason = args.get("reason")
            if (run["pageContext"] or {}).get("bridge"):
                message = None  # Keep unverified model narration out of the activity log.
            if reason not in ("AUTH_REQUIRED", "MANUAL_ONLY_STEP", "NO_CANCELLATION_PATH_FOUND", "UNKNOWN_PAGE_STATE"):
                reason = "MANUAL_ONLY_STEP"
            task = await mark_waiting(ctx, task, run, reason, message,
                                      "AUTHENTICATION_REQUIRED" if reason == "AUTH_REQUIRED" else None)
    elif command and (name != "navigate_to_url" or run["browserMode"] == "cloud" or (run["pageContext"] or {}).get("bridge")) and (task["status"] != "verifying" or name in {"verify_cancellation", "observe_page"}):
        if name == "navigate_to_url" and not public_route(command["url"], task["providerUrl"]):
            # Answer immediately. Persisting the pending call would retain an untrusted URL.
            if (run["pageContext"] or {}).get("bridge"):
                await answer(ctx, run, call, {"state": "waiting_for_customer", "reason": "review_destination"})
                return await view(ctx, await mark_waiting(ctx, task, run, "REVIEW_DESTINATION"), run)
            await answer(ctx, run, call, {"state": "blocked", "reason": "unsafe_url"})
            return await view(ctx, task, run)
        await save_run(ctx, run, pending={"call": call, "dispatch": command})
        if ((run["browserMode"] == "extension" and not (run["pageContext"] or {}).get("bridge"))
                or (name == "observe_page" and not run["pageContext"])):
            task = await change(ctx, task, task["status"], MESSAGES[name])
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


async def verify(ctx, task, run, evidence):
    matched = evidence_outcome(task["providerUrl"], evidence)
    if not matched:
        return None
    outcome, phrase = matched
    at = now()
    values = {"autoRenew": False, "updatedAt": at}
    if outcome == "immediate":
        values.update(status="cancelled", cancelledAt=at)
    saved = await get_subscription(ctx.db, ctx.owner, task["subscriptionId"])
    if provider_destination(saved["websiteUrl"] or "") != provider_destination(task["providerUrl"]):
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
    await throttle(f"live-result:{owner.id}", 42, 60)
    ctx = AgentContext(db, owner)
    task, run = await run_for(ctx, task_id, lock=True)
    authorize(run, body.capability)
    if run["browserMode"] != "extension" or (run["pageContext"] or {}).get("bridge"):
        raise ApiError(409, "browser_mode", "The in-app browser handles this task.")
    return await apply_observation(ctx, task, run, body)


async def apply_observation(ctx, task, run, body):
    pending = run["pending"]
    if body.callId in run["answered"]:
        return await view(ctx, task, run)
    if not pending or pending["call"]["id"] != body.callId or task["status"] not in ("running", "verifying"):
        raise ApiError(409, "stale_call", "The browser action is no longer authorized.")
    if body.state == "auth":
        task = await wait_for_auth(ctx, task, run, body.reason)
        return await view(ctx, task, run)
    if (run["browserMode"] == "cloud" or (run["pageContext"] or {}).get("bridge")) and body.state in ("stale", "error") and pending["call"]["tool_name"] in ("observe_page", "verify_cancellation"):
        task = await mark_waiting(ctx, task, run, "UNKNOWN_PAGE_STATE")
        return await view(ctx, task, run)
    if (run["browserMode"] == "cloud" or (run["pageContext"] or {}).get("bridge")) and body.page and body.observation_id and body.state == "ok":
        task = await record_observation(ctx, task, run, body, pending["call"]["tool_name"])
        if task["status"] == "waiting_for_login":
            return await view(ctx, task, run)
    if (run["pageContext"] or {}).get("bridge") and body.state in {"blocked", "stale", "error"}:
        task = await change(ctx, task, task["status"], "Chrome did not complete the last action. Checking another route.")
    confirmed = (task["status"] == "verifying" and body.state == "ok" and
                 pending["call"]["tool_name"] in ("observe_page", "verify_cancellation") and
                 evidence_outcome(task["providerUrl"], body.evidence))
    await answer(ctx, run, pending["call"], body.observation() | {"verified": bool(confirmed)})
    if confirmed:
        task = await verify(ctx, task, run, body.evidence)
    return await view(ctx, task, run)


def subscription_context(body):
    fields = discover(body.facts, body.observation_id, origin=body.page.origin, offers=[])["fields"]
    return bool(body.evidence or {"next_renewal", "auto_renew", "subscription_status"} & fields.keys())


def account_context(body):
    return body.page.account_visible or subscription_context(body) or has_cancellation_control(body)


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
    elif action in ("click_element", "navigate_to_url"):
        message = ("Opened a control and read the updated provider page." if digest != context.get("fingerprint")
                   else "The provider page stayed on the same screen.")
        task = await change(ctx, task, task["status"], message)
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
                observation = await check_ready(task, run, body.capability) if run["browserMode"] == "cloud" else None
                context = run["pageContext"] or {}
                if context.get("bridge"):
                    proof = context.get("ready_probe") or {}
                    if proof.get("until", 0) < datetime.now(UTC).timestamp():
                        raise ApiError(409, "sign_in_pending", "Check the signed-in provider tab and try again.")
                    observation = BrowserResult.model_validate(proof["result"] | {"capability": body.capability,
                        "callId": pending["call"]["id"] if pending else "ready"})
                    await save_run(ctx, run, pageContext=context | {"ready_probe": None})
                if observation:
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
            approval = (await db.execute(update(AgentApproval).where(*approval_scope(ctx, task_id),
                AgentApproval.c.id == body.approvalId, AgentApproval.c.decision == "pending")
                .values(decision="approved", decidedAt=now()).returning(AgentApproval.c.id))).scalar_one_or_none()
            if approval is None:
                raise ApiError(409, "stale_approval", "This approval is no longer pending.")
            await answer(ctx, run, pending["call"], {"state": "customer_clicked", "instruction": "Call verify_cancellation now."})
            if run["browserMode"] == "cloud":
                await save_run(ctx, run, pageContext=(run["pageContext"] or {}) | {"phase": "verification", "blockedReason": None, "controls": []})
            task = await change(ctx, task, "verifying", "Checking the provider after your manual confirmation.")
        else:
            raise ApiError(409, "invalid_transition", "This control is unavailable for the current task.")
    return await view(ctx, task, run)

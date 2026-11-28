"""Authenticated coordination for a single customer-controlled provider tab."""
import asyncio
import re
from datetime import timedelta
from secrets import compare_digest, token_hex
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .agent import APPROVAL_TYPE, TERMINAL, AgentContext, active_task, approval_scope, owned_task, task_scope, task_view
from .cloud_browser import create_browser, operate_browser, preview_url, release_browser
from .config import settings
from .db import session
from .errors import ApiError, missing
from .h_agents import h_request, start_h_session
from .models import AgentApproval, AgentEvent, CancellationConfirmation, CancellationTask, LiveBrowserRun, Subscription
from .records import audit, get_subscription, plan_filter, revision
from .schemas import Envelope, Input
from .security import Owner, iso, now, owner_for, throttle

router = APIRouter(prefix="/api/v1/live-cancellations")
Tx = Annotated[AsyncSession, Depends(session, scope="function")]
MESSAGES = {
    "observe_page": "Reading the provider page.", "click_element": "Following a membership link.",
    "highlight_element": "Highlighting a control on the provider page.", "scroll_page": "Reading more of the provider page.",
    "verify_cancellation": "Checking the provider for confirmation.",
}
SENSITIVE = re.compile(r"[^\s@]+@[^\s@]+|(?:\d[ .()-]?){7,}|https?://|\b(?:password|passcode|token|otp|secret)\s*[:=]\s*\S+", re.I)
FIXTURE = "http://127.0.0.1:4173"
GRAMMARLY = "https://account.grammarly.com/subscription"


def clean(value: str) -> str:
    return SENSITIVE.sub("[redacted]", " ".join(value.split()))[:220]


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


class Start(Input):
    subscriptionId: UUID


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
    reason: Literal["outside_provider", "billing_redirect"] | None = None
    lines: list[Annotated[str, Field(max_length=220)]] = Field(default_factory=list, max_length=24)
    elements: list[Element] = Field(default_factory=list, max_length=40)
    evidence: list[Annotated[str, Field(max_length=220)]] = Field(default_factory=list, max_length=8)

    def observation(self) -> dict:
        if self.state != "ok":
            return {"state": self.state}
        return {"state": self.state, "lines": [clean(line) for line in self.lines],
                "elements": [element.model_dump() | {"label": clean(element.label)} for element in self.elements]}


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
    payload.update(providerUrl=task["providerUrl"], capability=run["capability"], expiresAt=iso(run["expiresAt"]),
                   outcome=run["outcome"], command=None, browserMode=run["browserMode"],
                   browserReady=bool(run["browserTargetId"]) and task["status"] not in TERMINAL)
    if run["browserMode"] == "extension" and task["status"] in ("running", "verifying") and pending and pending.get("dispatch"):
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
                     "browserMode": browser_mode(destination)}}


def browser_mode(destination):
    return "cloud" if settings().cloud_browser_ready and destination and destination.startswith("https://") else "extension"


@router.post("")
async def start(db: Tx, owner: Viewer, body: Start):
    await throttle(f"live-start:{owner.id}", 10, 60)
    ctx = AgentContext(db, owner)
    # Serialize task creation against another live start for this subscription.
    await db.execute(select(Subscription.c.id).where(*plan_filter(owner), Subscription.c.id == body.subscriptionId).with_for_update())
    item = await get_subscription(db, owner, body.subscriptionId)
    url = item["websiteUrl"] or ""
    destination = provider_destination(url)
    if message := unavailable_message(url, destination):
        raise ApiError(409, "provider_unavailable", message)
    if item["status"] != "active" or not item["autoRenew"]:
        raise ApiError(409, "already_cancelled", "This subscription is cancelled or already has renewal disabled.")
    existing = await active_task(ctx, item["id"])
    if existing:
        return await view(ctx, *(await run_for(ctx, existing)))
    at = now()
    task = (await db.execute(insert(CancellationTask).values(
        workspaceId=owner.id, subscriptionId=item["id"], providerUrl=destination, mode="live", status="starting",
        scenario="standard", stage="account", startedAt=at, updatedAt=at,
    ).returning(CancellationTask))).mappings().one()
    run = (await db.execute(insert(LiveBrowserRun).values(
        taskId=task["id"], workspaceId=owner.id, subscriptionId=item["id"], capability=token_hex(32),
        expiresAt=at + timedelta(minutes=15), browserMode=browser_mode(destination),
    ).returning(LiveBrowserRun))).mappings().one()
    await audit(db, item, "attempt", "Started a live cancellation")
    return await view(ctx, task, run)


@router.get("/{task_id}/preview")
async def browser_preview(db: Tx, owner: Viewer, task_id: UUID):
    await throttle(f"live-preview:{owner.id}", 20, 60)
    task, run = await run_for(AgentContext(db, owner), task_id)
    if not run["browserTargetId"] or not run["browserSessionId"] or task["status"] in TERMINAL or run["expiresAt"] <= now():
        raise missing("Live browser")
    return {"data": {"url": await preview_url(run["browserSessionId"])}}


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
    if name in {"observe_page", "verify_cancellation"}:
        return {"id": call_id, "tool": name}
    return None


async def answer(ctx, run, call, result):
    await h_request("POST", f"sessions/{run['sessionId']}/tool_results",
                    {"kind": "tool_result", "tool_req": call, "result": result})
    await save_run(ctx, run, pending=None, answered=[*run["answered"], call["id"]])


@router.post("/{task_id}/poll")
async def poll(db: Tx, owner: Viewer, task_id: UUID, body: Grant):
    await throttle(f"live-poll:{owner.id}", 42, 60)
    ctx = AgentContext(db, owner)
    task, run = await run_for(ctx, task_id, lock=True)
    authorize(run, body.capability)
    if task["status"] not in ("starting", "running", "verifying"):
        return await view(ctx, task, run)
    if run["browserMode"] == "cloud":
        if not run["browserSessionId"]:
            await save_run(ctx, run, browserSessionId=await create_browser())
            return await view(ctx, task, run)
        if not run["browserTargetId"]:
            target = await operate_browser(run["browserSessionId"], task["providerUrl"])
            await save_run(ctx, run, browserTargetId=target)
            task = await change(ctx, task, "starting", "Opened the in-app browser.")
            return await view(ctx, task, run)
        if run["pending"] and (command := run["pending"].get("dispatch")):
            observation = await operate_browser(run["browserSessionId"], task["providerUrl"], command, run["browserTargetId"])
            result = BrowserResult.model_validate(observation | {"capability": body.capability, "callId": command["id"]})
            return await apply_observation(ctx, task, run, result)
    if run["pending"]:
        return await view(ctx, task, run)
    if not run["sessionId"]:
        await save_run(ctx, run, sessionId=await start_h_session(task_id))
        task = await change(ctx, task, "running", "Connected to H Agents.")
        return await view(ctx, task, run)
    status = await h_request("GET", f"sessions/{run['sessionId']}/status")
    if status.get("status") in {"completed", "failed", "interrupted", "timed_out"}:
        task = await finish(ctx, task, run, "failed", "The agent ended without verified cancellation.", "unverified")
        return await view(ctx, task, run)
    calls = [call for call in (status.get("pending_tool_calls") or []) if call["id"] not in run["answered"]]
    if not calls:
        return await view(ctx, task, run)
    call = calls[0]
    name = call["tool_name"]
    command = dispatch(call)
    if name in ("request_user_input", "request_approval") and task["status"] != "verifying":
        message = clean(str(call.get("args", {}).get("message", ""))) or "Review the provider page."
        await save_run(ctx, run, pending={"call": call})
        if name == "request_approval":
            await db.execute(insert(AgentApproval).values(taskId=task_id, workspaceId=owner.id, actionType=APPROVAL_TYPE,
                                                          proposedAction=message))
            task = await change(ctx, task, "waiting_for_approval", "Review the terms before confirming on the provider website.")
        else:
            task = await change(ctx, task, "waiting_for_login", message)
    elif command and (task["status"] != "verifying" or name in {"verify_cancellation", "observe_page"}):
        await save_run(ctx, run, pending={"call": call, "dispatch": command})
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
    if run["browserMode"] != "extension":
        raise ApiError(409, "browser_mode", "The in-app browser handles this task.")
    return await apply_observation(ctx, task, run, body)


async def apply_observation(ctx, task, run, body):
    pending = run["pending"]
    if body.callId in run["answered"]:
        return await view(ctx, task, run)
    if not pending or pending["call"]["id"] != body.callId or task["status"] not in ("running", "verifying"):
        raise ApiError(409, "stale_call", "The browser action is no longer authorized.")
    if body.state == "auth":
        message = ("The browser left the subscription website. Finish signing in or return to the billing page."
                   if body.reason else "Complete sign-in or the security check on the provider page.")
        task = await change(ctx, task, "waiting_for_login", message,
                            pausedFrom=task["status"])
        return await view(ctx, task, run)
    confirmed = (task["status"] == "verifying" and body.state == "ok" and
                 pending["call"]["tool_name"] in ("observe_page", "verify_cancellation") and
                 evidence_outcome(task["providerUrl"], body.evidence))
    await answer(ctx, run, pending["call"], body.observation() | {"verified": bool(confirmed)})
    if confirmed:
        task = await verify(ctx, task, run, body.evidence)
    return await view(ctx, task, run)


async def check_ready(task, run, grant):
    browser_id, target_id = run["browserSessionId"], run["browserTargetId"]
    if not browser_id or not target_id:
        raise ApiError(409, "browser_not_ready", "The in-app browser is still opening.")
    url = task["providerUrl"]
    probe = {"id": "ready-check", "tool": "observe_page"}
    result = await operate_browser(browser_id, url, probe, target_id)
    if result.get("reason") == "billing_redirect":
        await operate_browser(browser_id, url, {"tool": "open_billing"}, target_id)
        result = await operate_browser(browser_id, url, probe, target_id)
    if result.get("state") == "stale" or result.get("reason") == "billing_redirect":
        await asyncio.sleep(0.35)
        result = await operate_browser(browser_id, url, probe, target_id)
    if result.get("reason") == "billing_redirect":
        raise ApiError(409, "page_not_ready", "The billing page is still opening. Let it finish, then continue.")
    if result.get("reason") == "outside_provider":
        raise ApiError(409, "outside_provider", "This tab is still outside the provider’s billing site. Finish signing in, then select Return to billing.")
    if result.get("state") == "auth":
        raise ApiError(409, "sign_in_pending", "The provider still shows sign-in or a security check. Finish it in the live browser before resuming.")
    if result.get("state") != "ok":
        raise ApiError(409, "page_not_ready", "The billing page is still loading. Wait for it to open, then try again.")
    pending = run["pending"]
    return BrowserResult.model_validate(result | {"capability": grant, "callId": pending["call"]["id"] if pending else probe["id"]})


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
            task = await change(ctx, task, task["pausedFrom"] or "running", "Resumed browser controls.", pausedFrom=None)
        elif action == "open_billing" and status == "waiting_for_login" and run["browserMode"] == "cloud":
            if not run["browserSessionId"] or not run["browserTargetId"]:
                raise ApiError(409, "browser_not_ready", "The in-app browser is still opening.")
            await operate_browser(run["browserSessionId"], task["providerUrl"], {"tool": "open_billing"}, run["browserTargetId"])
            task = await change(ctx, task, status, "Returned to the provider’s billing page. Check the page before resuming.")
        elif action == "ready" and status == "waiting_for_login":
            fresh = await check_ready(task, run, body.capability) if run["browserMode"] == "cloud" else None
            message = "Provider page checked. Continuing toward the cancellation controls." if fresh else "Customer is ready. Reading the page again."
            task = await change(ctx, task, task["pausedFrom"] or "running", message, pausedFrom=None)
            if pending:
                if fresh and pending["call"]["tool_name"] in ("observe_page", "verify_cancellation"):
                    return await apply_observation(ctx, task, run, fresh)
                response = {"state": "ready", "observation": fresh.observation()} if fresh else {"state": "ready", "observe_again": True}
                await answer(ctx, run, pending["call"], response)
        elif action == "approve" and status == "waiting_for_approval" and pending:
            approval = (await db.execute(update(AgentApproval).where(*approval_scope(ctx, task_id),
                AgentApproval.c.id == body.approvalId, AgentApproval.c.decision == "pending")
                .values(decision="approved", decidedAt=now()).returning(AgentApproval.c.id))).scalar_one_or_none()
            if approval is None:
                raise ApiError(409, "stale_approval", "This approval is no longer pending.")
            await answer(ctx, run, pending["call"], {"state": "customer_clicked", "instruction": "Call verify_cancellation now."})
            task = await change(ctx, task, "verifying", "Checking the provider after your manual confirmation.")
        else:
            raise ApiError(409, "invalid_transition", "This control is unavailable for the current task.")
    return await view(ctx, task, run)

"""Task-bound Chrome bridge. PostgreSQL fences concurrent connections across workers."""
import asyncio
import hashlib
import json
import re
import time
from secrets import compare_digest, token_hex
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from . import live_browser as live
from .agent import AgentContext, TERMINAL
from .db import sessions
from .errors import ApiError
from .h_agents import use_h_client
from .security import Owner, throttle

router = APIRouter()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@router.post("/api/v1/live-cancellations/{task_id}/pair")
async def ticket(task_id: UUID, body: live.Grant, db: live.Tx, owner: live.Viewer):
    await throttle(f"extension-pair:{owner.id}", 20, 60)
    ctx = AgentContext(db, owner)
    task, run = await live.run_for(ctx, task_id, lock=True)
    live.authorize(run, body.capability)
    context = run["pageContext"] or {}
    if task["status"] in TERMINAL or not context.get("bridge"):
        raise ApiError(409, "closed", "This task cannot pair a browser.")
    value = token_hex(32)
    await live.save_run(ctx, run, pageContext=context | {"bridge": context["bridge"] |
                        {"ticket": digest(value), "until": time.time() + 40}})
    return {"data": {"ticket": value, "workspace": str(owner.id)}}


async def receive(socket, seconds):
    raw = await asyncio.wait_for(socket.receive_text(), seconds)
    if len(raw) > 64000:
        raise ValueError()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError()
    return data


@router.websocket("/ws/extension")
async def bridge(socket: WebSocket):
    with use_h_client(getattr(socket.app.state, "h_client", None)):
        await serve(socket)


async def serve(socket: WebSocket):
    origin = socket.headers.get("origin", "")
    if not re.fullmatch(r"chrome-extension://[a-p]{32}", origin) or (
        socket.url.scheme != "wss" and socket.url.hostname not in ("127.0.0.1", "localhost", "testserver")
    ):
        await socket.close(code=1008)
        return
    await socket.accept()
    try:
        hello = await receive(socket, 5)
        owner = Owner(UUID(hello["workspace"]), "account")
        task_id = UUID(hello["task"])
        nonce = token_hex(16)
        tab = hello["tab"]
        if type(tab) is not int or tab < 0:
            raise ValueError()
        async with sessions().begin() as db:
            ctx = AgentContext(db, owner)
            task, run = await live.run_for(ctx, task_id, lock=True)
            context = run["pageContext"] or {}
            binding = dict(context.get("bridge") or {})
            live.authorize(run, hello["capability"])
            if (task["status"] in TERMINAL or origin != "chrome-extension://" + binding["extension"]
                    or binding.get("until", 0) < time.time()
                    or (not context.get("batch") and binding.get("tab", tab) != tab)
                    or not compare_digest(binding["instance"], digest(hello["proof"]))
                    or not compare_digest(binding["ticket"], digest(hello["ticket"]))
                    or hello["provider"] != live.origin_for(task["providerUrl"])):
                raise ValueError()
            binding.pop("ticket")
            binding.update(tab=tab, socket=nonce)
            await live.save_run(ctx, run, pageContext=context | {"bridge": binding})
        await socket.send_json({"type": "connected"})
        while True:
            request = await receive(socket, 28)
            async with sessions().begin() as db:
                ctx = AgentContext(db, owner)
                task, run = await live.run_for(ctx, task_id, lock=True)
                context = run["pageContext"]
                if task["status"] in TERMINAL or context["bridge"]["socket"] != nonce:
                    raise ValueError()
                live.authorize(run, hello["capability"])
                pending = run["pending"] or {}
                if request.get("type") == "probe" and task["status"] == "waiting_for_login":
                    command = {"id": "probe:" + token_hex(12), "tool": "observe_page"}
                elif request.get("type") == "pull" and task["status"] == "waiting_for_approval" and pending.get("highlight"):
                    command = pending["highlight"]
                elif request.get("type") == "pull" and task["status"] in ("running", "verifying") and pending.get("dispatch"):
                    command, reason = live.browser_command(run, pending["dispatch"], task["providerUrl"])
                    if command and command["tool"] in ("click_element", "navigate_to_url"):
                        signature = live.action_signature(run, command)
                        if signature in context.get("history", []) and context.get("sent") != command["id"]:
                            command, reason = None, "repeated_action"
                        elif context.get("sent") != command["id"]:
                            await live.save_run(ctx, run, pageContext=context | {"sent": command["id"],
                                "history": (context.get("history", []) + [signature])[-40:]})
                    if not command:
                        attempted = pending["dispatch"]
                        selected = next((entry for entry in context.get("controls", [])
                                         if entry["id"] == attempted.get("element")), None)
                        ambiguous = reason == "blocked" and selected and live.classify(live.ControlEvidence.model_validate(selected)) == "UNKNOWN"
                        if ambiguous or reason == "unsafe_url":
                            await live.answer(ctx, run, pending["call"], {"state": "waiting_for_customer", "reason": "review_destination"})
                            await live.mark_waiting(ctx, task, run, "REVIEW_DESTINATION")
                        else:
                            await live.change(ctx, task, task["status"], "Skipped a blocked or outdated action. The provider page did not move.")
                            await live.answer(ctx, run, pending["call"], {"state": "blocked", "reason": reason})
                elif request.get("type") == "pull":
                    command = None
                else:
                    raise ValueError()
            if not command:
                await socket.send_json({"type": "idle"})
                continue
            await socket.send_json({"type": "command", "command": command})
            reply = await receive(socket, 10)
            if reply.get("id") != command["id"] or reply.get("type") != "result":
                raise ValueError()
            body = live.BrowserResult.model_validate(reply["observation"] | {"capability": hello["capability"], "callId": command["id"]})
            if body.page and body.page.origin != hello["provider"]:
                raise ValueError()
            async with sessions().begin() as db:
                ctx = AgentContext(db, owner)
                task, run = await live.run_for(ctx, task_id, lock=True)
                live.authorize(run, hello["capability"])
                context = run["pageContext"]
                if context["bridge"]["socket"] != nonce:
                    raise ValueError()
                if request["type"] == "probe":
                    ok = (task["status"] == "waiting_for_login" and body.state == "ok" and body.page and body.observation_id
                          and (context.get("blockedReason") not in {"AUTH_REQUIRED", "UNSAFE_EXTERNAL_PAGE"} or live.account_context(body)))
                    result = body.model_dump(exclude={"capability", "callId"})
                    if body.page:
                        result["page"]["account_visible"] = body.page.account_visible
                    await live.save_run(ctx, run, pageContext=context | {"ready_probe":
                        {"until": time.time() + 12, "result": result} if ok else None})
                elif command["id"].startswith("approval:") and (run["pending"] or {}).get("highlight") == command:
                    await live.save_run(ctx, run, pending={"call": run["pending"]["call"]})
                elif command["tool"] in {"open_cached_route", "open_provider_entry"}:
                    await apply_cached_navigation(ctx, task, run, command, body)
                else:
                    await live.apply_observation(ctx, task, run, body)
            await socket.send_json({"type": "ack", "id": command["id"]})
    except WebSocketDisconnect:
        return
    except (ValueError, KeyError, TypeError, ValidationError, TimeoutError, ApiError):
        await socket.close(code=1008)


async def apply_cached_navigation(ctx, task, run, command, body):
    pending = run["pending"]
    if task["status"] != "running" or not pending or pending.get("dispatch") != command:
        return
    context = run["pageContext"]
    if command["tool"] == "open_cached_route":
        route = command["url"]
        domain = urlsplit(task["providerUrl"]).hostname
        if body.state == "ok" and body.page and body.observation_id and body.page.public_route == route and live.has_cancellation_control(body):
            await live.save_cached_cancel_url(ctx.db, domain, route)
            await live.save_run(ctx, run, pageContext=context | {"route_status": "hit", "last_saved_route": route})
        else:
            if body.state == "ok":
                await live.invalidate_cached_cancel_url(ctx.db, domain, route)
            await live.save_run(ctx, run, pageContext=context | {"route_status": "fallback", "controls": []},
                pending=pending | {"dispatch": {"id": "fallback:" + token_hex(16), "tool": "open_provider_entry",
                                                "url": task["providerUrl"]}})
            return
    body.callId = pending["call"]["id"]
    await live.apply_observation(ctx, task, run, body)

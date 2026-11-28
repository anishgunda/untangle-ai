import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import date, timedelta
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import delete, select, update

from untangle import security
from untangle.config import settings
from untangle.db import sessions
from untangle.main import create_app
from untangle.models import CancellationConfirmation, CancellationTask, ClerkIdentityEvent, User, WebhookReceipt, Workspace

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Set TEST_DATABASE_URL to a migrated test PostgreSQL database.")
API = "/api/v1"
ISSUER = "https://clerk.example.invalid"
ORIGIN = "http://127.0.0.1:3100"
AUDIENCE = "untangle-tests"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = KEY.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
PRICE = {
    "provider": "Test Cloud", "plan": "Plus", "website": "https://cloud.example", "category": "Storage",
    "amount": 15.99, "currency": "GBP", "cycle": "monthly", "nextBilling": (date.today() + timedelta(days=5)).isoformat(),
    "reminder": "3", "notes": "", "autoRenew": True, "icon": "cloud", "color": "sky",
}


def auth(user_id: str, **overrides):
    now = int(time.time())
    claims = {"iss": ISSUER, "sub": user_id, "sid": "sess_test_01", "iat": now, "nbf": now - 1,
              "exp": now + 90, "aud": AUDIENCE, "azp": ORIGIN, **overrides}
    return {"Authorization": "Bearer " + jwt.encode(claims, KEY, algorithm="RS256")}


def result(response, status: int):
    assert response.status_code == status, response.text
    return response.json()["data"]


@pytest.fixture
async def api(monkeypatch):
    prefix = "user_it_" + uuid4().hex
    webhook_key = secrets.token_bytes(32)
    variables = {
        "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "CLERK_ISSUER": ISSUER, "CLERK_JWT_KEY": PUBLIC,
        "CLERK_AUDIENCE": AUDIENCE, "CLERK_AUTHORIZED_PARTIES": ORIGIN, "APP_ORIGINS": ORIGIN,
        "DEMO_SESSION_SECRET": secrets.token_hex(48), "DEMO_COOKIE_SECURE": "false",
        "CLERK_WEBHOOK_SIGNING_SECRET": "whsec_" + base64.b64encode(webhook_key).decode(),
    }
    for key, value in variables.items():
        monkeypatch.setenv(key, value)
    settings.cache_clear()

    async def fixture_profile(_user):
        return "Test Member", "fixture@example.invalid"

    monkeypatch.setattr(security, "fetch_clerk_profile", fixture_profile)
    app = create_app()
    demos = set()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            yield client, prefix, webhook_key, demos
        async with sessions().begin() as tx:
            await tx.execute(delete(Workspace).where(Workspace.c.kind == "demo", Workspace.c.id.in_(demos)))
            for table, column in ((User, User.c.clerkUserId), (ClerkIdentityEvent, ClerkIdentityEvent.c.clerkUserId),
                                  (WebhookReceipt, WebhookReceipt.c.id)):
                await tx.execute(delete(table).where(column.startswith(prefix, autoescape=True)))
    settings.cache_clear()


@pytest.mark.asyncio
async def test_authentication_and_empty_provisioning(api):
    client, prefix, _, _ = api
    subject = prefix + "_a"
    assert (await client.get(API + "/subscriptions")).status_code == 401
    assert (await client.get(API + "/subscriptions", headers={"Authorization": "Bearer invalid"})).status_code == 401
    for claims in ({"iss": "https://wrong.example"}, {"aud": "wrong"}, {"azp": "https://wrong.example"},
                   {"exp": int(time.time()) - 20}, {"sts": "pending"}):
        response = await client.get(API + "/workspace", headers=auth(subject, **claims))
        assert response.status_code == 401
    assert result(await client.get(API + "/profile", headers=auth(subject)), 200)["displayName"] == "Test Member"
    workspace = result(await client.get(API + "/workspace", headers=auth(subject)), 200)
    assert workspace["mode"] == "account" and workspace["subscriptions"] == workspace["history"] == workspace["activities"] == []
    assert (await client.post(API + "/demo/reset", headers=auth(subject))).status_code == 403


@pytest.mark.asyncio
async def test_live_browser_tool_loop_requires_provider_evidence(api, monkeypatch):
    from untangle import live_browser

    client, prefix, _, _ = api
    monkeypatch.setenv("HAI_API_KEY", "test-transport")
    monkeypatch.setenv("LIVE_BROWSER_LOCAL_FIXTURE", "true")
    settings.cache_clear()
    calls = [
        {"id": "observe", "tool_name": "observe_page", "args": {}},
        {"id": "approval", "tool_name": "request_approval", "args": {"message": "No cancellation fee."}},
        {"id": "inconclusive", "tool_name": "verify_cancellation", "args": {}},
        {"id": "receipt", "tool_name": "verify_cancellation", "args": {}},
    ]
    answered = []

    async def start_h(_task):
        return "fixture-session"

    async def h_request(method, path, body=None):
        if path.endswith("/status"):
            return {"status": "awaiting_tool_results", "pending_tool_calls": [calls[len(answered)]]}
        assert method == "POST" and path.endswith("/tool_results")
        assert body["tool_req"] == calls[len(answered)]
        answered.append(body["tool_req"]["id"])
        return {}

    monkeypatch.setattr(live_browser, "start_h_session", start_h)
    monkeypatch.setattr(live_browser, "h_request", h_request)
    base = API + "/live-cancellations"
    headers = auth(prefix + "_owner") | {"Origin": ORIGIN}
    other = auth(prefix + "_other") | {"Origin": ORIGIN}
    assert (await client.post(base, headers={"Origin": ORIGIN}, json={"subscriptionId": str(uuid4())})).status_code == 401
    item = result(await client.post(API + "/subscriptions", headers=headers, json=PRICE | {"website": live_browser.FIXTURE + "/"}), 201)
    # Restore a pre-bridge row to exercise the historical extension result contract.
    task = result(await client.post(base, headers=headers, json={"subscriptionId": item["id"],
        "pairing": {"extension":"a"*32, "instance":"1"*64}}), 200)
    async with sessions().begin() as db:
        await db.execute(update(live_browser.LiveBrowserRun).where(
            live_browser.LiveBrowserRun.c.taskId == UUID(task["id"])).values(pageContext=None))
    path = base + "/" + task["id"]
    grant = {"capability": task["capability"]}
    current = base + "/subscriptions/" + item["id"]
    assert result(await client.get(current, headers=headers), 200)["task"]["id"] == task["id"]
    assert (await client.get(current, headers=other)).status_code == 404
    assert (await client.post(path + "/poll", headers=other, json=grant)).status_code == 404
    assert (await client.post(path + "/poll", headers=headers, json={"capability": "f" * 64})).status_code == 404
    assert result(await client.post(path + "/poll", headers=headers, json=grant), 200)["status"] == "running"
    command = result(await client.post(path + "/poll", headers=headers, json=grant), 200)["command"]
    assert command["tool"] == "observe_page"
    observed = grant | {"callId": command["id"], "state": "auth"}
    assert result(await client.post(path + "/result", headers=headers, json=observed), 200)["status"] == "waiting_for_login"
    assert answered == []
    ready = grant | {"action": "ready"}
    assert result(await client.post(path + "/control", headers=headers, json=ready), 200)["status"] == "running"
    approval = result(await client.post(path + "/poll", headers=headers, json=grant), 200)["approval"]
    assert result(await client.get(API + "/subscriptions/" + item["id"], headers=headers), 200)["status"] == "active"
    approve = grant | {"action": "approve", "approvalId": approval["id"]}
    assert result(await client.post(path + "/control", headers=headers, json=approve), 200)["status"] == "verifying"
    command = result(await client.post(path + "/poll", headers=headers, json=grant), 200)["command"]
    ambiguous = grant | {"callId": command["id"], "state": "ok", "evidence": ["Would you like to cancel?"]}
    assert result(await client.post(path + "/result", headers=headers, json=ambiguous), 200)["status"] == "verifying"
    assert result(await client.get(API + "/subscriptions/" + item["id"], headers=headers), 200)["status"] == "active"
    command = result(await client.post(path + "/poll", headers=headers, json=grant), 200)["command"]
    receipt = grant | {"callId": command["id"], "state": "ok", "evidence": ["Membership cancelled"]}
    completed = result(await client.post(path + "/result", headers=headers, json=receipt), 200)
    assert completed["status"] == "completed" and completed["outcome"] == "immediate"
    assert result(await client.post(path + "/result", headers=headers, json=receipt), 200)["status"] == "completed"
    assert answered == ["observe", "approval", "inconclusive", "receipt"]
    assert result(await client.get(API + "/subscriptions/" + item["id"], headers=headers), 200)["status"] == "cancelled"
    savings = result(await client.get(API + "/savings?currency=GBP", headers=headers), 200)
    assert savings["verifiedAvoidedAnnualForecast"] == 191.88
    assert savings["simulatedAvoidedAnnualForecast"] == 0


def test_unknown_provider_receipt_requires_an_explicit_outcome():
    from untangle.live_browser import evidence_outcome

    website = "https://billing.example.org/manage"
    assert evidence_outcome(website, ["Your subscription will not renew if you confirm."]) is None
    assert evidence_outcome(website, ["Your subscription has been canceled."]) == (
        "renewal_disabled", "Your subscription has been canceled",
    )


@pytest.mark.asyncio
async def test_cloud_cancellation_needs_no_extension_and_keeps_manual_handoff(api, monkeypatch):
    from untangle import live_browser

    client, prefix, _, _ = api
    monkeypatch.setenv("HAI_API_KEY", "fixture-key")
    monkeypatch.setenv("BROWSERBASE_API_KEY", "fixture-key")
    monkeypatch.setenv("BROWSERBASE_PROJECT_ID", "fixture-project")
    settings.cache_clear()
    calls = [
        {"id": "observe", "tool_name": "observe_page", "args": {}},
        {"id": "approve", "tool_name": "request_approval", "args": {"message": "Review the final terms."}},
        {"id": "verify", "tool_name": "verify_cancellation", "args": {}},
    ]
    answered = []
    operated = []
    released = []
    ready_checks = iter([
        {"state": "auth"},
        {"state": "auth", "reason": "auth_redirect"},
        {"state": "auth", "reason": "outside_provider"},
        {"state": "auth", "reason": "billing_redirect"},
        {"state": "ok", "lines": ["Subscription settings"],
         "observation_id": "11111111-1111-4111-8111-111111111111",
         "page": {"origin": PRICE["website"], "path": "fixture-billing", "title": "Subscription settings"},
         "facts": [{"label": "Plan", "value": "Starter"}, {"label": "Price", "value": "GBP 29.99"},
                   {"label": "Subscription status", "value": "Active"}],
         "controls": [{"id": "11111111-1111-4111-8111-111111111111:0", "kind": "unknown",
                       "role": "button", "label": "Cancel subscription"}]},
    ])

    async def create():
        return "browser-fixture"

    async def browser(browser_id, url, command=None, target_id=None):
        assert browser_id == "browser-fixture" and url == PRICE["website"] + "/"
        operated.append(command)
        if command is None:
            return "target-fixture"
        assert target_id == "target-fixture"
        if command["tool"] == "open_billing":
            return "target-fixture"
        if command["id"] == "ready-check":
            return next(ready_checks)
        if command["tool"] == "observe_page":
            return {"state": "auth"}
        return {"state": "ok", "evidence": ["Your subscription will not renew."]}

    async def preview(browser_id, target_id):
        assert target_id == "target-fixture"
        assert browser_id == "browser-fixture"
        return "https://live.browserbase.com/fixture"

    async def release(browser_id):
        released.append(browser_id)

    async def start_h(_task):
        return "agent-fixture"

    async def h_request(method, path, body=None):
        if path.endswith("/status"):
            return {"status": "awaiting_tool_results", "pending_tool_calls": [calls[len(answered)]]}
        assert method == "POST" and path.endswith("/tool_results")
        answered.append(body)
        return {}

    monkeypatch.setattr(live_browser, "create_browser", create)
    monkeypatch.setattr(live_browser, "operate_browser", browser)
    monkeypatch.setattr(live_browser, "preview_url", preview)
    monkeypatch.setattr(live_browser, "release_browser", release)
    monkeypatch.setattr(live_browser, "start_h_session", start_h)
    monkeypatch.setattr(live_browser, "h_request", h_request)

    headers = auth(prefix + "_user") | {"Origin": ORIGIN}
    stranger = auth(prefix + "_stranger") | {"Origin": ORIGIN}
    item = result(await client.post(API + "/subscriptions", headers=headers, json=PRICE), 201)
    base = API + "/live-cancellations"
    new = result(await client.post(base, headers=headers, json={"subscriptionId": item["id"]}), 200)
    assert new["browserMode"] == "cloud" and new["browserReady"] is False
    path = base + "/" + new["id"]
    grant = {"capability": new["capability"]}

    async def poll():
        step = result(await client.post(path + "/poll", headers=headers, json=grant), 200)
        assert step["command"] is None
        return step

    assert (await poll())["status"] == "starting"
    assert (await poll())["browserReady"] is True
    assert (await client.get(path + "/preview", headers=stranger)).status_code == 404
    assert result(await client.get(path + "/preview", headers=headers), 200)["url"].startswith("https://live.browserbase.com/")
    assert (await poll())["status"] == "running"
    assert (await poll())["status"] == "running"
    assert (await client.post(path + "/result", headers=headers, json=grant | {"callId": "observe", "state": "ok"})).status_code == 409
    assert (await poll())["status"] == "waiting_for_login"
    assert len(operated) == 2 and not answered
    assert (await poll())["status"] == "waiting_for_login"
    assert len(operated) == 2
    ready = grant | {"action": "ready"}
    response = await client.post(path + "/control", headers=headers, json=ready)
    assert response.status_code == 409 and response.json()["error"]["code"] == "sign_in_pending"
    assert not answered
    response = await client.post(path + "/control", headers=headers, json=ready)
    assert response.status_code == 409 and response.json()["error"]["code"] == "sign_in_pending"
    assert "Return to billing" not in response.json()["error"]["message"]
    assert not answered and all(command is None or command["tool"] != "open_billing" for command in operated)
    response = await client.post(path + "/control", headers=headers, json=ready)
    assert response.status_code == 409 and response.json()["error"]["code"] == "outside_provider"
    assert (await poll())["status"] == "waiting_for_login" and not answered
    response = await client.post(path + "/control", headers=headers, json=grant | {"action": "open_billing"})
    assert result(response, 200)["status"] == "waiting_for_login" and not answered
    response = await client.post(path + "/control", headers=headers, json=ready)
    resumed = result(response, 200)
    assert resumed["status"] == "running"
    assert resumed["discovery"]["fields"]["plan_name"]["display"] == "Starter"
    assert resumed["discovery"]["fields"]["price"]["raw"] == "GBP 29.99"
    assert result(await client.get(API + "/subscriptions/" + item["id"], headers=headers), 200)["amount"] == item["amount"]
    assert answered[0]["result"]["lines"] == ["Subscription settings"]
    assert [command["tool"] for command in operated if command][-3:] == ["observe_page", "open_billing", "observe_page"]
    approval = (await poll())["approval"]
    assert approval and not released
    assert operated[-1]["tool"] == "highlight_element"
    response = await client.post(path + "/control", headers=headers, json=grant | {"action": "approve", "approvalId": approval["id"]})
    assert result(response, 200)["status"] == "verifying"
    assert (await poll())["status"] == "verifying"
    complete = await poll()
    assert complete["status"] == "completed" and complete["outcome"] == "renewal_disabled"
    assert released == ["browser-fixture"]
    assert (await client.get(path + "/preview", headers=headers)).status_code == 404


@pytest.mark.asyncio
async def test_cloud_task_validates_postgres_cached_route_before_reporting_hit(api, monkeypatch):
    from untangle import live_browser
    from untangle.models import ProviderCancellationRoute
    from untangle.provider_routes import get_cached_cancel_url, save_cached_cancel_url

    client, prefix, _, _ = api
    for key in ("HAI_API_KEY", "BROWSERBASE_API_KEY", "BROWSERBASE_PROJECT_ID"):
        monkeypatch.setenv(key, "fixture")
    settings.cache_clear()
    domain = f"billing.{prefix.replace('_', '-')}.example"
    origin = f"https://{domain}"
    saved, cached = origin + "/subscription", origin + "/cancellation-options"
    pointer = {"url": saved, "valid": True}
    visited = []
    snapshot = str(uuid4())

    async def create():
        return "browser"

    async def browser(session, url, command=None, target_id=None):
        assert session == "browser"
        if command is None or command["tool"] == "open_billing":
            visited.append(url)
            pointer["url"] = url
            return "tab"
        assert target_id == "tab"
        controls = [{"id": snapshot + ":0", "role": "button", "label": "Cancel subscription", "kind": "unknown"}]
        return {"state": "ok", "observation_id": snapshot, "page": {"origin": origin, "path": "page",
                "url": pointer["url"], "public_route": pointer["url"]}, "controls": controls if pointer["valid"] else []}

    async def release(_session):
        pass

    async def agent(_task):
        return "agent"

    async def h_request(*_args, **_kwargs):
        return {"status": "running"}

    monkeypatch.setattr(live_browser, "create_browser", create)
    monkeypatch.setattr(live_browser, "operate_browser", browser)
    monkeypatch.setattr(live_browser, "release_browser", release)
    monkeypatch.setattr(live_browser, "start_h_session", agent)
    monkeypatch.setattr(live_browser, "h_request", h_request)
    headers = auth(prefix + "_user") | {"Origin": ORIGIN}
    listing = result(await client.post(API + "/subscriptions", headers=headers, json=PRICE | {"website": saved}), 201)
    base = API + "/live-cancellations"

    async def run_browser():
        run = result(await client.post(base, headers=headers, json={"subscriptionId": listing["id"]}), 200)
        assert run["route_status"] == "checking" and not run["cache_hit"]
        path, grant = base + "/" + run["id"], {"capability": run["capability"]}
        for _ in range(3):
            run = result(await client.post(path + "/poll", headers=headers, json=grant), 200)
        return run, path, grant

    try:
        async with sessions().begin() as db:
            await save_cached_cancel_url(db, domain, cached)
        run, path, grant = await run_browser()
        assert run["cache_hit"] and run["route_status"] == "hit" and visited == [cached]
        result(await client.post(path + "/control", headers=headers, json=grant | {"action": "stop"}), 200)

        pointer["valid"] = False
        run, path, grant = await run_browser()
        assert not run["cache_hit"] and run["route_status"] == "fallback" and visited == [cached, cached, saved]
        result(await client.post(path + "/poll", headers=headers, json=grant), 200)
        assert visited == [cached, cached, saved]
        async with sessions().begin() as db:
            assert await get_cached_cancel_url(db, domain) is None
            failures = await db.scalar(select(ProviderCancellationRoute.c.failure_count).where(
                ProviderCancellationRoute.c.provider_domain == domain))
            assert failures == 1
    finally:
        async with sessions().begin() as db:
            await db.execute(delete(ProviderCancellationRoute).where(ProviderCancellationRoute.c.provider_domain == domain))


@pytest.mark.asyncio
@pytest.mark.parametrize(("website", "destination"), [
    ("https://grammarly.com/", "https://account.grammarly.com/subscription"),
    ("https://app.grammarly.com/", "https://account.grammarly.com/subscription"),
    ("https://billing.example.org/manage", "https://billing.example.org/manage"),
    ("http://billing.example.org/manage", None),
    ("", None),
])
async def test_live_cancellation_accepts_saved_https_provider(api, monkeypatch, website, destination):
    client, prefix, _, _ = api
    monkeypatch.setenv("HAI_API_KEY", "fixture-key")
    settings.cache_clear()
    headers = auth(prefix + "_owner") | {"Origin": ORIGIN}
    item = result(await client.post(API + "/subscriptions", headers=headers, json=PRICE | {"website": website}), 201)
    base = API + "/live-cancellations"
    lookup = result(await client.get(base + "/subscriptions/" + item["id"], headers=headers), 200)
    assert lookup["providerUrl"] == destination
    assert lookup["available"] == bool(destination)
    response = await client.post(base, headers=headers, json={"subscriptionId": item["id"],
        "pairing": {"extension":"a"*32, "instance":"1"*64}})
    if destination:
        assert result(response, 200)["providerUrl"] == destination
    else:
        assert response.status_code == 409
        assert lookup["message"]


@pytest.mark.asyncio
async def test_subscription_crud_and_cross_user_isolation(api):
    client, prefix, _, _ = api
    owner, stranger = auth(prefix + "_a"), auth(prefix + "_b")
    assert (await client.post(API + "/subscriptions", headers=owner, json={**PRICE, "userId": prefix})).status_code == 400
    assert (await client.post(API + "/subscriptions", headers={**owner, "Origin": "https://wrong.example"}, json=PRICE)).status_code == 403
    assert (await client.post(API + "/subscriptions", headers=owner, content=b"x" * 17000)).status_code == 413
    sub = result(await client.post(API + "/subscriptions", headers=owner, json=PRICE), 201)
    result(await client.post(API + "/subscriptions", headers=owner, json={**PRICE, "amount": 10, "cycle": "weekly", "currency": "USD"}), 201)
    matching = result(await client.get(API + "/subscriptions?q=Cloud&currency=GBP&limit=1", headers=owner), 200)
    assert matching["total"] == 1 and matching["items"][0]["id"] == sub["id"]
    path = API + "/subscriptions/" + sub["id"]
    task = result(await client.post(API + "/tasks/cancel", headers=owner, json={"subscriptionId": sub["id"]}), 201)
    task_path = API + "/tasks/" + task["id"]
    for method in ("GET", "PATCH", "DELETE"):
        opts = {"json": {"amount": 12}} if method == "PATCH" else {}
        assert (await client.request(method, path, headers=stranger, **opts)).status_code == 404
    assert (await client.get(task_path, headers=stranger)).status_code == 404
    assert (await client.get(task_path + "/events", headers=stranger)).status_code == 404
    assert (await client.post(task_path + "/approve", headers=stranger, json={"approvalId": str(uuid4())})).status_code == 404
    assert result(await client.get(API + "/subscriptions", headers=stranger), 200)["total"] == 0
    assert result(await client.patch(path, headers=owner, json={"amount": 12}), 200)["amount"] == 12
    summary = result(await client.get(API + "/dashboard/summary", headers=owner), 200)
    assert {entry["currency"]: entry["yearly"] for entry in summary["totals"]} == {"GBP": 144, "USD": 520, "EUR": 0}
    assert result(await client.get(API + "/dashboard/spending?currency=GBP", headers=owner), 200)["history"][-1]["spend"] == 12
    assert len(result(await client.get(API + "/dashboard/upcoming-renewals", headers=owner), 200)) == 2
    result(await client.delete(path, headers=owner), 200)
    assert (await client.get(path, headers=owner)).status_code == 404
    assert result(await client.get(API + "/activity?type=deleted", headers=owner), 200)["total"] == 1
    assert result(await client.patch(API + "/settings", headers=owner, json={"currency": "USD", "reminder": "7"}), 200)["currency"] == "USD"


@pytest.mark.asyncio
async def test_demo_cookie_isolation_reset_and_exit(api):
    client, _, _, demos = api
    session = API + "/demo/session"
    first = await client.post(session, headers={"accept": "text/html", "origin": ORIGIN})
    assert first.status_code == 303 and first.headers["location"] == "/dashboard"
    assert "httponly" in first.headers["set-cookie"].lower()
    token_a = client.cookies.get(security.DEMO_COOKIE)
    demos.add(security.demo_identity(token_a)[0])
    result(await client.post(API + "/subscriptions", json={**PRICE, "provider": "Demo visitor A"}), 201)
    client.cookies.clear()
    result(await client.post(session), 201)
    token_b = client.cookies.get(security.DEMO_COOKIE)
    demos.add(security.demo_identity(token_b)[0])
    assert result(await client.get(API + "/subscriptions"), 200)["total"] == 7
    client.cookies.clear()
    tampered = token_a[:-2] + ("11" if token_a.endswith("00") else "00")
    assert (await client.get(API + "/subscriptions", headers={"cookie": f"{security.DEMO_COOKIE}={tampered}"})).status_code == 401
    headers = {"cookie": f"{security.DEMO_COOKIE}={token_a}"}
    assert result(await client.get(API + "/subscriptions", headers=headers), 200)["total"] == 8
    result(await client.post(API + "/demo/reset", headers=headers), 200)
    assert result(await client.get(API + "/subscriptions", headers=headers), 200)["total"] == 7
    result(await client.delete(session, headers=headers), 200)
    assert (await client.get(API + "/subscriptions", headers=headers)).status_code == 401
    other = {"cookie": f"{security.DEMO_COOKIE}={token_b}", "origin": ORIGIN}
    response = await client.post(session + "/exit", headers=other)
    assert response.status_code == 303 and response.headers["location"] == "/sign-in"
    assert (await client.get(API + "/subscriptions", headers=other)).status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("guest", [True, False])
async def test_simulated_approval_is_safe_and_only_changes_guest_subscriptions(api, guest):
    client, prefix, _, demos = api
    headers = auth(prefix + "_a")
    if guest:
        headers = {"Origin": ORIGIN}
        assert (await client.post(API + "/demo/session", headers=headers)).status_code in (200, 201, 303)
        demos.add(security.demo_identity(client.cookies.get(security.DEMO_COOKIE))[0])
    sub = result(await client.post(API + "/subscriptions", headers=headers, json=PRICE), 201)
    task_payload = {"subscriptionId": sub["id"], "scenario": "login"}
    starts = await asyncio.gather(*(client.post(API + "/tasks/cancel", headers=headers, json=task_payload) for _ in range(2)))
    task, duplicate = (result(response, 201) for response in starts)
    assert task["id"] == duplicate["id"]
    target = API + "/tasks/" + task["id"]

    async def expire_step():
        async with sessions().begin() as tx:
            await tx.execute(update(CancellationTask).where(CancellationTask.c.id == UUID(task["id"]))
                             .values(dueAt=security.now() - timedelta(seconds=1)))

    assert result(await client.post(target + "/pause", headers=headers), 200)["status"] == "paused"
    assert result(await client.post(target + "/resume", headers=headers), 200)["status"] == "starting"
    await expire_step()
    assert result(await client.get(target, headers=headers), 200)["status"] == "waiting_for_login"
    assert result(await client.post(target + "/login", headers=headers), 200)["status"] == "running"
    await expire_step()
    waiting = result(await client.get(target, headers=headers), 200)
    assert waiting["status"] == "waiting_for_approval"
    assert (await client.post(target + "/approve", headers=headers, json={"approvalId": str(uuid4())})).status_code == 409
    approval = {"approvalId": waiting["approval"]["id"]}
    decisions = await asyncio.gather(*(client.post(target + "/approve", headers=headers, json=approval) for _ in range(2)))
    assert sorted(response.status_code for response in decisions) == [200, 409]
    subscription_path = API + "/subscriptions/" + sub["id"]
    assert result(await client.get(subscription_path, headers=headers), 200)["status"] == "active"
    await expire_step()
    assert result(await client.get(target, headers=headers), 200)["status"] == "completed"
    assert result(await client.get(subscription_path, headers=headers), 200)["status"] == ("cancelled" if guest else "active")
    assert result(await client.get(API + "/savings?currency=GBP", headers=headers), 200)["simulatedAvoidedAnnualForecast"] == 191.88
    async with sessions().begin() as tx:
        proof = (await tx.execute(select(CancellationConfirmation).where(CancellationConfirmation.c.taskId == UUID(task["id"])))).mappings().one()
        assert proof["evidenceMetadata"]["simulated"] is True


@pytest.mark.asyncio
async def test_clerk_webhook_signatures_replay_and_deletion(api):
    client, prefix, key, _ = api
    integration_user = prefix + "_webhook"
    path = API + "/webhooks/clerk"
    timestamp = str(int(time.time()))
    milliseconds = int(time.time() * 1000)

    async def send(event, suffix, happened, valid=True):
        identity = prefix + suffix
        body = json.dumps({"type": event, "timestamp": happened, "data": {"id": integration_user, "first_name": "Webhook"}})
        signature = base64.b64encode(hmac.new(key, f"{identity}.{timestamp}.{body}".encode(), hashlib.sha256).digest()).decode()
        return await client.post(path, content=body, headers={"svix-id": identity, "svix-timestamp": timestamp,
                                 "svix-signature": "v1," + (signature if valid else "invalid")})

    assert (await send("user.created", "_forged", milliseconds, False)).status_code == 400
    assert result(await send("user.created", "_created", milliseconds), 200)["result"] == "applied"
    assert result(await send("user.created", "_created", milliseconds), 200)["result"] == "duplicate"
    assert result(await send("user.updated", "_earlier", milliseconds - 10), 200)["result"] == "stale"
    assert result(await send("user.deleted", "_deleted", milliseconds + 1), 200)["result"] == "applied"
    assert (await client.get(API + "/workspace", headers=auth(integration_user))).status_code == 401

@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("EXTENSION_TEST_NODE"), reason="Set EXTENSION_TEST_NODE and build extension for the real Chrome bridge test.")
async def test_real_extension_fixture(api, monkeypatch):
    """Actual WebSocket + Chromium + PostgreSQL. Only Clerk issuance and H are fixtures."""
    import subprocess
    from pathlib import Path
    import uvicorn
    from untangle import live_browser

    client, prefix, _, _ = api
    monkeypatch.setenv("HAI_API_KEY", "fixture")
    monkeypatch.setenv("LIVE_BROWSER_LOCAL_FIXTURE", "true")
    settings.cache_clear()
    headers = auth(prefix + "_bridge") | {"Origin": ORIGIN}
    item = result(await client.post(API + "/subscriptions", headers=headers, json=PRICE | {
        "website": live_browser.FIXTURE + "/sign-in.html"}), 201)
    next_call = {"id": "first", "tool_name": "observe_page", "args": {}}

    async def start_h(_task):
        return "fixture"

    async def h(method, path, body=None):
        nonlocal next_call
        if method == "GET":
            return {"pending_tool_calls": [next_call]}
        command = body["tool_req"]["id"]
        if command == "first":
            assert any(entry["label"] == "Billing" for entry in body["result"]["controls"])
            next_call = {"id": "external", "tool_name": "navigate_to_url", "args": {"url": "https://one.google.com"}}
        elif command == "external":
            assert body["result"] == {"state": "waiting_for_customer", "reason": "review_destination"}
            next_call = {"id": "handoff", "tool_name": "request_user_input",
                         "args": {"reason": "MANUAL_ONLY_STEP", "message": "Open billing manually."}}
        elif command == "handoff":
            assert body["result"]["reason"] == "use_click_element"
            next_call = {"id": "expand", "tool_name": "click_element", "args": {"element": body["result"]["element"]}}
        elif command == "expand":
            observation = body["result"]
            element = next(entry["id"] for entry in observation["controls"] if entry["label"] == "Manage membership")
            next_call = {"id": "manage", "tool_name": "click_element", "args": {"element": element}}
        elif command == "manage":
            assert any(e["action_class"] == "FINAL_CANCELLATION" for e in body["result"].get("controls", [])), body["result"]
            final = next(e for e in body["result"]["controls"] if e["action_class"] == "FINAL_CANCELLATION")
            next_call = {"id": "consent", "tool_name": "request_approval", "args": {"message": "Review the terms.", "element": final["id"]}}
        elif command == "consent":
            next_call = {"id": "verify", "tool_name": "verify_cancellation", "args": {}}
        return {}

    monkeypatch.setattr(live_browser, "start_h_session", start_h)
    monkeypatch.setattr(live_browser, "h_request", h)
    server = uvicorn.Server(uvicorn.Config(client._transport.app, host="127.0.0.1", port=8000, lifespan="off", log_level="warning"))
    serving = asyncio.create_task(server.serve())
    try:
        for _ in range(100):
            if server.started:
                break
            await asyncio.sleep(.05)
        assert server.started
        root = Path(__file__).resolve().parents[2]
        run = await asyncio.to_thread(subprocess.run, [os.environ["EXTENSION_TEST_NODE"], "extension/smoke.mjs"],
            cwd=root, capture_output=True, text=True, timeout=75, env=os.environ | {
                "EXTENSION_TEST_TOKEN": headers["Authorization"], "EXTENSION_TEST_SUBSCRIPTION": item["id"]})
        assert run.returncode == 0, run.stderr
    finally:
        server.should_exit = True
        await serving

@pytest.mark.asyncio
async def test_extension_ticket_isolation_and_replay(api, monkeypatch):
    from types import SimpleNamespace
    from fastapi import WebSocketDisconnect
    from untangle import extension_bridge as bridge

    client, prefix, _, _ = api
    monkeypatch.setenv("HAI_API_KEY", "fixture")
    settings.cache_clear()
    owner = auth(prefix + "_owner") | {"Origin": ORIGIN}
    other = auth(prefix + "_other") | {"Origin": ORIGIN}
    item = result(await client.post(API + "/subscriptions", headers=owner, json=PRICE), 201)
    base = API + "/live-cancellations"
    extension, secret = "a" * 32, secrets.token_hex(32)
    task = result(await client.post(base, headers=owner, json={"subscriptionId": item["id"], "pairing": {
        "extension": extension, "instance": bridge.digest(secret)}}), 200)
    # An unfinished task from the rollback must not be resumed as a paired task.
    async with sessions().begin() as db:
        await db.execute(update(bridge.live.LiveBrowserRun).where(
            bridge.live.LiveBrowserRun.c.taskId == UUID(task["id"])).values(pageContext=None))
    previous = task
    task = result(await client.post(base, headers=owner, json={"subscriptionId": item["id"], "pairing": {
        "extension": extension, "instance": bridge.digest(secret)}}), 200)
    assert task["paired"] and task["id"] != previous["id"]
    path = base + "/" + task["id"]
    grant = {"capability": task["capability"]}
    assert (await client.post(path + "/pair", headers=other, json=grant)).status_code == 404
    assert (await client.post(path + "/result", headers=owner, json=grant | {"callId":"invented","state":"ok"})).status_code == 409
    pair = result(await client.post(path + "/pair", headers=owner, json=grant), 200)
    hello = grant | pair | {"task":task["id"],"tab":10,"proof":secret,"provider":PRICE["website"]}

    class Socket:
        url = SimpleNamespace(scheme="wss", hostname="example.org")

        def __init__(self, message, origin):
            self.headers = {"origin": origin}
            self.message, self.connected = message, False

        async def accept(self):
            pass

        async def close(self, code):
            assert code == 1008

        async def receive_text(self):
            if self.message is None:
                raise WebSocketDisconnect()
            message, self.message = self.message, None
            return json.dumps(message)

        async def send_json(self, payload):
            self.connected = payload == {"type":"connected"}

    async def allowed(message, origin="chrome-extension://" + extension):
        socket = Socket(message, origin)
        await bridge.serve(socket)
        return socket.connected

    assert not await allowed(hello, ORIGIN)
    assert not await allowed(hello | {"proof": "another installation"})
    assert not await allowed(hello | {"workspace":str(uuid4())})
    assert await allowed(hello)
    assert not await allowed(hello)
    fresh = result(await client.post(path + "/pair", headers=owner, json=grant), 200)
    assert not await allowed(hello | fresh | {"tab":12})
    assert await allowed(hello | fresh)
    await client.post(path + "/control", headers=owner, json=grant | {"action":"stop"})
    assert (await client.post(path + "/pair", headers=owner, json=grant)).status_code == 409

def test_amazon_starts_at_prime_membership_and_preserves_explicit_links():
    from untangle.live_browser import provider_destination

    expected = "https://www.amazon.co.uk/gp/subs/primeclub/account/homepage.html"
    assert provider_destination("https://amazon.co.uk/") == expected
    assert provider_destination("https://www.amazon.co.uk/prime") == expected
    assert provider_destination("https://www.amazon.co.uk/gp/video/settings") == "https://www.amazon.co.uk/gp/video/settings"


def test_gemini_uses_the_documented_google_one_settings_page():
    from untangle.live_browser import provider_destination

    assert provider_destination("https://gemini.google.com/app") == "https://one.google.com/settings"
    assert provider_destination("https://gemini.google.com.example.org/app") == "https://gemini.google.com.example.org/app"


@pytest.mark.asyncio
async def test_paired_route_lookup_and_fallback(api, monkeypatch):
    from untangle import live_browser as live
    from untangle.agent import AgentContext
    from untangle.extension_bridge import apply_cached_navigation
    from untangle.provider_routes import get_cached_cancel_url, save_cached_cancel_url
    from untangle.security import Owner

    client, prefix, _, _ = api
    monkeypatch.setenv("HAI_API_KEY", "fixture")
    settings.cache_clear()
    host = "cache-" + uuid4().hex + ".example"
    entry = f"https://{host}/account"
    route = f"https://{host}/billing"
    headers = auth(prefix + "_cache") | {"Origin": ORIGIN}
    base = API + "/live-cancellations"
    calls = iter([
        {"id":"lookup", "tool_name":"lookup_cancellation_route", "args":{}},
        {"id":"visit", "tool_name":"navigate_to_url", "args":{"url":route}},
    ])
    answers = []
    async def start_h(_task):
        return "fixture"
    async def h(method, _path, body=None):
        if method == "GET":
            return {"pending_tool_calls":[next(calls)]}
        answers.append(body["result"])
        return {}

    monkeypatch.setattr(live, "start_h_session", start_h)
    monkeypatch.setattr(live, "h_request", h)
    item = result(await client.post(API + "/subscriptions", headers=headers, json=PRICE | {"website":entry}), 201)
    task = result(await client.post(base, headers=headers, json={"subscriptionId":item["id"], "pairing":{
        "extension":"a"*32, "instance":"1"*64}}), 200)
    path = base + "/" + task["id"]
    grant = {"capability":task["capability"]}
    from untangle.models import ProviderCancellationRoute

    try:
        async with sessions().begin() as db:
            await save_cached_cancel_url(db, host, route)
        pair = result(await client.post(path + "/pair", headers=headers, json=grant), 200)
        for _ in range(3):
            result(await client.post(path + "/poll", headers=headers, json=grant), 200)
        assert answers == [{"state":"found", "url":route}]
        ctx_owner = Owner(UUID(pair["workspace"]), "account")
        async with sessions().begin() as db:
            ctx = AgentContext(db, ctx_owner)
            task_row, run = await live.run_for(ctx, UUID(task["id"]), lock=True)
            command = run["pending"]["dispatch"]
            assert command == {"id":"visit", "tool":"open_cached_route", "url":route}
            snapshot = str(uuid4())
            body = live.BrowserResult(capability=task["capability"], callId="visit",
                state="ok", observation_id=snapshot,
                page=live.Page(origin=f"https://{host}", path="billing", public_route=route))
            await apply_cached_navigation(ctx, task_row, run, command, body)
            fallback = run["pending"]["dispatch"]
            assert fallback["tool"] == "open_provider_entry" and fallback["url"] == entry
            assert await get_cached_cancel_url(db, host) is None
            body.page = live.Page(origin=f"https://{host}", path="entry")
            await apply_cached_navigation(ctx, task_row, run, fallback, body)
            assert run["pending"] is None and run["pageContext"]["route_status"] == "fallback"
        assert answers[-1]["observation_id"] == snapshot
    finally:
        async with sessions().begin() as db:
            await db.execute(delete(ProviderCancellationRoute).where(ProviderCancellationRoute.c.provider_domain == host))

@pytest.mark.asyncio
async def test_budget_batch_reuses_four_tasks_and_admits_three(api, monkeypatch):
    from untangle import live_browser as live
    from untangle.models import LiveBrowserRun

    client, prefix, _, _ = api
    monkeypatch.setenv("HAI_API_KEY", "fixture")
    monkeypatch.setenv("HAI_CONCURRENCY", "3")
    settings.cache_clear()
    headers = auth(prefix + "_budget") | {"Origin": ORIGIN}
    outsider = auth(prefix + "_outsider") | {"Origin": ORIGIN}
    base = API + "/budget"
    subscriptions = [
        result(await client.post(API + "/subscriptions", headers=headers,
            json=PRICE | {"provider": f"Batch provider {index}", "website": f"https://vendor{index}.example/billing"}), 201)
        for index in range(4)
    ]
    budget = {"currency": "GBP", "targetMinor": 3000, "preferences": "Keep Batch provider 1"}
    result(await client.put(base, headers=headers, json=budget), 200)
    assert result(await client.get(base, headers=headers), 200)["budget"] == budget
    assert result(await client.get(base, headers=outsider), 200)["budget"] is None
    from untangle import budget as planner

    async def plan_h(method, path, body=None, **_kwargs):
        if method == "POST":
            payload = json.loads(body["messages"])
            assert payload["keepPreferences"] == budget["preferences"]
            assert subscriptions[1]["id"] not in {entry["id"] for entry in payload["subscriptions"]}
            return {"id": str(uuid4())}
        if path.endswith("/status"):
            return {"status": "completed"}
        return {"latest_answer": json.dumps([
            {"id": subscriptions[0]["id"], "reason": "You can skip this plan."},
            {"id": subscriptions[1]["id"], "reason": "This plan is protected."},
        ])}

    monkeypatch.setattr(planner, "h_request", plan_h)
    recommendations = result(await client.post(base + "/suggestions", headers=headers, json=budget), 200)
    assert [entry["id"] for entry in recommendations] == [subscriptions[0]["id"]]

    started = []
    async def start_h(task_id):
        await asyncio.sleep(.025)
        started.append(str(task_id))
        return str(uuid4())
    async def h_request(_method, _path, _body=None):
        return {"status": "running"}
    monkeypatch.setattr(live, "start_h_session", start_h)
    monkeypatch.setattr(live, "h_request", h_request)
    request_body = {"requestId": str(uuid4()), "subscriptionIds": [item["id"] for item in subscriptions],
                    "pairing": {"extension": "a" * 32, "instance": "1" * 64}}
    tasks = result(await client.post(base + "/cancellations", headers=headers, json=request_body), 200)
    repeated = result(await client.post(base + "/cancellations", headers=headers, json=request_body), 200)
    assert [task["id"] for task in tasks] == [task["id"] for task in repeated]
    assert all(task["status"] == "created" and task["batched"] for task in tasks)
    assert not result(await client.get(base + "/cancellations", headers=outsider), 200)

    # Simulate the four provider tabs acknowledging the real pairing handshake.
    async with sessions().begin() as db:
        for task in tasks:
            row = await db.scalar(select(LiveBrowserRun.c.pageContext).where(LiveBrowserRun.c.taskId == UUID(task["id"])))
            row["bridge"]["socket"] = "fixture"
            await db.execute(update(LiveBrowserRun).where(LiveBrowserRun.c.taskId == UUID(task["id"])).values(pageContext=row))
    async def invoke(task, operation="poll", **body):
        response = await client.post(API + "/live-cancellations/" + task["id"] + "/" + operation,
            headers=headers, json={"capability": task["capability"], **body})
        return result(response, 200)

    for _ in range(3):
        await asyncio.gather(*(invoke(task) for task in tasks))
    visible = result(await client.get(base + "/cancellations", headers=headers), 200)
    assert len(started) == 3
    queued = next(task for task in visible if task["status"] == "created")
    running = next(task for task in visible if task["status"] == "running")
    await invoke(running, "control", action="stop")
    assert (await invoke(queued))["status"] == "running"
    assert len(started) == 4 and len(set(started)) == 4

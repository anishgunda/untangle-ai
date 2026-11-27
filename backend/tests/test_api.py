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
async def test_only_verified_approval_cancels_and_concurrency_is_safe(api):
    client, prefix, _, _ = api
    headers = auth(prefix + "_a")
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
    assert result(await client.get(subscription_path, headers=headers), 200)["status"] == "cancelled"
    assert result(await client.get(API + "/savings", headers=headers), 200)["simulatedAvoidedAnnualForecast"] == 191.88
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

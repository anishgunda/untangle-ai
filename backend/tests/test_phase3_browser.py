import asyncio
from datetime import UTC, datetime
from socket import AF_INET, IPPROTO_TCP, SOCK_STREAM
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from untangle import cloud_browser, live_browser
from untangle.browser_observation import ControlEvidence, classify
from untangle.provider_routes import public_route


@pytest.mark.asyncio
async def test_browser_create_retries_with_project_default_timeout(monkeypatch):
    requests = []

    async def request(method, *, body):
        requests.append(dict(body))
        if len(requests) == 1:
            raise cloud_browser.ApiError(503, "browser_session_options", "Rejected")
        return {"id": "11111111-1111-4111-8111-111111111111"}

    monkeypatch.setattr(cloud_browser, "browser_request", request)
    await cloud_browser.create_browser()
    assert requests[0]["timeout"] == 900
    assert "timeout" not in requests[1]
    assert requests[0]["browserSettings"] == requests[1]["browserSettings"]


@pytest.mark.asyncio
async def test_preview_prefers_task_tab_and_supports_session_fallback(monkeypatch):
    page_url = "https://browserbase.com/devtools-fullscreen/fixture"
    session_url = "https://www.browserbase.com/devtools/fixture"
    debug = {"pages": [{"id": "task-tab", "debuggerFullscreenUrl": page_url}], "debuggerUrl": session_url}
    monkeypatch.setattr(cloud_browser, "browser_request", AsyncMock(return_value=debug))
    assert await cloud_browser.preview_url("session", "task-tab") == page_url
    assert await cloud_browser.preview_url("session", "other-tab") == session_url

PROVIDER = "https://billing.vendor.example/subscription"
LINK = "https://billing.vendor.example/cancellation-options"
ID = "11111111-1111-4111-8111-111111111111"
NEW_ID = "22222222-2222-4222-8222-222222222222"
GRANT = "f" * 64


def observation(url=LINK, *, final=True):
    return {"state": "ok", "observation_id": NEW_ID, "page": {"origin": "https://billing.vendor.example",
            "path": "new-path", "url": url, "public_route": url, "title": "Subscription settings"},
            "controls": [{"id": NEW_ID + ":0", "role": "button", "label": "Cancel subscription", "kind": "unknown"}] if final else []}


@pytest.mark.asyncio
async def test_external_oauth_provenance_pauses_then_ready_requires_account_evidence(monkeypatch):
    login = "https://tenant.identityvendor.com/protocol/openid-connect/authorize"
    recent = [{"url": PROVIDER}, {"url": login}, {"url": "https://tenant.identityvendor.com/verify"}]
    assert cloud_browser.is_auth_redirect(recent[-1]["url"], PROVIDER, recent)
    assert cloud_browser.is_auth_redirect("https://login.vendor.example/", PROVIDER, [])
    assert not cloud_browser.is_auth_redirect(login, PROVIDER, [{"url": "https://other.example/"}])
    assert not cloud_browser.is_auth_redirect("https://unrelated.example/", PROVIDER, recent)
    run = {"browserSessionId": "one-session", "browserTargetId": "one-tab", "pending": None,
           "pageContext": {"blockedReason": "AUTH_REQUIRED"}}
    browser = AsyncMock(return_value={"state": "auth", "reason": "auth_redirect"})
    monkeypatch.setattr(live_browser, "operate_browser", browser)
    with pytest.raises(live_browser.ApiError) as pending:
        await live_browser.check_ready({"providerUrl": PROVIDER}, run, GRANT)
    assert pending.value.code == "sign_in_pending" and browser.await_count == 1

    public = observation(PROVIDER, final=False)
    browser.return_value = public
    with pytest.raises(live_browser.ApiError) as unverified:
        await live_browser.check_ready({"providerUrl": PROVIDER}, run, GRANT)
    assert unverified.value.code == "sign_in_pending"

    browser.side_effect = [observation("https://billing.vendor.example/account", final=False), "one-tab",
                           public | {"facts": [{"label": "Subscription status", "value": "Active"}]}]
    resumed = await live_browser.check_ready({"providerUrl": PROVIDER}, run, GRANT)
    assert resumed.observation_id == NEW_ID
    assert [call.args[2]["tool"] for call in browser.await_args_list[-3:]] == ["observe_page", "open_billing", "observe_page"]
    assert all(call.args[0] == "one-session" and call.args[3] == "one-tab" for call in browser.await_args_list)


@pytest.mark.asyncio
async def test_direct_navigation_blocks_unsafe_and_returns_fresh_controls(monkeypatch):
    item = ControlEvidence(id=ID + ":0", role="link", kind="link", label="Cancel subscription", destination="/cancellation-options")
    assert classify(item) == "SAFE_NAVIGATION"
    context = {"at": datetime.now(UTC).isoformat(), "path": "before", "controls": [item.model_dump()]}
    run = {"pageContext": context, "browserSessionId": "browser", "browserTargetId": "tab", "pending": {"call": {"id": "move"}}}
    command = {"tool": "navigate_to_url", "id": "move", "url": LINK}
    for url in ("https://evil.example/cancellation-options", "https://127.0.0.1/billing",
                "https://user@billing.vendor.example/billing", "http://billing.vendor.example/billing",
                LINK + "?access_token=secret", "https://billing.vendor.example/account/123456/billing"):
        assert live_browser.browser_command(run, command | {"url": url}, PROVIDER) == (None, "unsafe_url")
    browser = AsyncMock(side_effect=[{"state": "ok"}, observation()])
    monkeypatch.setattr(live_browser, "operate_browser", browser)

    async def save(_ctx, run, **changes):
        run.update(changes)

    async def apply(_ctx, _task, _run, body):
        return body

    monkeypatch.setattr(live_browser, "save_run", save)
    monkeypatch.setattr(live_browser, "apply_observation", apply)
    fresh = await live_browser.execute_cloud(None, {"providerUrl": PROVIDER}, run, command, GRANT)
    assert fresh.observation_id == NEW_ID and fresh.controls[0].id != item.id
    assert all(call.args[0] == "browser" and call.args[3] == "tab" for call in browser.await_args_list)
    assert browser.await_args_list[0].args[2]["element"] == item.id
    assert browser.await_args_list[1].args[2]["tool"] == "observe_page"
    assert live_browser.browser_command(run, command, PROVIDER) == (None, "repeated_url")


@pytest.mark.asyncio
async def test_cached_route_requires_relevant_controls_and_falls_back_once(monkeypatch):
    ctx, task = SimpleNamespace(db=object()), {"providerUrl": PROVIDER}
    def create_run():
        return {"browserSessionId": "browser", "browserTargetId": "tab", "pageContext": {
            "route_status": "checking", "cached_route": LINK}}

    hit, stale = create_run(), create_run()
    save_route, invalidate = AsyncMock(), AsyncMock()
    browser = AsyncMock(side_effect=["tab", observation(PROVIDER, final=False)])
    monkeypatch.setattr(live_browser, "save_cached_cancel_url", save_route)
    monkeypatch.setattr(live_browser, "invalidate_cached_cancel_url", invalidate)
    monkeypatch.setattr(live_browser, "operate_browser", browser)

    async def save(_ctx, run, **changes):
        run.update(changes)

    monkeypatch.setattr(live_browser, "save_run", save)
    hit_result = live_browser.BrowserResult.model_validate(observation() | {"capability": GRANT, "callId": "cached"})
    assert await live_browser.check_cached_route(ctx, task, hit, hit_result) is hit_result
    assert hit["pageContext"]["route_status"] == "hit"
    save_route.assert_awaited_once_with(ctx.db, "billing.vendor.example", LINK)
    no_controls = hit_result.model_copy(update={"controls": []})
    fallback = await live_browser.check_cached_route(ctx, task, stale, no_controls)
    assert fallback.page.url == PROVIDER and stale["pageContext"]["route_status"] == "fallback"
    assert await live_browser.check_cached_route(ctx, task, stale, fallback) is fallback
    invalidate.assert_awaited_once_with(ctx.db, "billing.vendor.example", LINK)
    assert browser.await_count == 2
    assert public_route("https://billing.vendor.example/account/A31DF/billing", PROVIDER) is None


def test_new_navigation_attempts_do_not_match_different_destinations():
    run = {"pageContext": {"fingerprint": "same-page"}}
    first = {"tool": "navigate_to_url", "url": LINK}
    assert live_browser.action_signature(run, first) != live_browser.action_signature(run, first | {"url": PROVIDER})


@pytest.mark.asyncio
async def test_browser_bridge_never_executes_tool_on_external_auth_page(monkeypatch):
    oauth = "https://tenant.identityvendor.com/oauth2/authorize?state=private"
    methods = []
    current = {"url": oauth, "id": "frame", "loaderId": "loaded"}

    async def command(method, params=None, session=None):
        methods.append(method)
        if method == "Target.attachToTarget":
            assert params["targetId"] == "tab"
            return {"sessionId": "cdp"}
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": current}}
        if method == "Page.getNavigationHistory":
            return {"entries": [{"url": PROVIDER}, {"url": oauth}], "currentIndex": 1}
        if method == "Page.createIsolatedWorld":
            return {"executionContextId": 1}
        if method == "Runtime.evaluate":
            return {"result": {"value": {"state": "ok", "nextUrl": LINK}}}
        if method == "Page.navigate":
            assert params["url"] == LINK
            current["url"] = LINK
            return {"loaderId": "loaded"}
        raise AssertionError(method)

    async def connect(browser):
        assert browser == "browser"
        return SimpleNamespace(command=command)

    async def fake_dns(_host, *_args, **_kwargs):
        return [(AF_INET, SOCK_STREAM, IPPROTO_TCP, "", (address, 443))]

    monkeypatch.setattr(cloud_browser, "browser_connection", connect)
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fake_dns)
    direct = {"tool": "navigate_to_url", "url": LINK, "element": ID + ":0"}
    assert await cloud_browser.operate_browser("browser", PROVIDER, direct, "tab") == {"state": "auth", "reason": "auth_redirect"}
    assert "Runtime.evaluate" not in methods and "Page.navigate" not in methods
    current["url"] = PROVIDER
    address = "192.168.1.5"
    assert await cloud_browser.operate_browser("browser", PROVIDER, direct, "tab") == {"state": "blocked", "reason": "unsafe_url"}
    address = "93.184.215.14"
    assert await cloud_browser.operate_browser("browser", PROVIDER, direct, "tab") == {"state": "ok"}
    assert current["url"] == LINK

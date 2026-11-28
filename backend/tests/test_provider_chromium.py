"""Run the same observation and action policy against three local provider fixtures."""
import asyncio
import functools
import os
import subprocess
import threading
from datetime import UTC, datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from untangle import cloud_browser
from untangle.browser_observation import ControlEvidence, FieldEvidence, classify, discover
from untangle.live_browser import browser_command, evidence_outcome


class FixtureHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("CHROMIUM_TEST_EXECUTABLE"), reason="Set CHROMIUM_TEST_EXECUTABLE for real Chromium fixtures.")
async def test_provider_flows_in_chromium(tmp_path, monkeypatch):
    fixtures = Path(__file__).with_name("fixtures") / "provider-flows"
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(FixtureHandler, directory=fixtures))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    profile = tmp_path / "profile"
    browser = subprocess.Popen([
        os.environ["CHROMIUM_TEST_EXECUTABLE"], "--headless", "--remote-debugging-port=0",
        "--no-first-run", "--disable-background-networking", f"--user-data-dir={profile}", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port_file = profile / "DevToolsActivePort"
        for _ in range(80):
            if port_file.exists():
                break
            await asyncio.sleep(0.1)
        port = port_file.read_text().splitlines()[0]
        endpoint = httpx.get(f"http://127.0.0.1:{port}/json/version", timeout=3).json()["webSocketDebuggerUrl"]

        async def browser_request(*_args):
            return {"status": "RUNNING", "connectUrl": endpoint}

        monkeypatch.setattr(cloud_browser, "browser_request", browser_request)
        monkeypatch.setattr(cloud_browser, "browser_url", lambda url, _scheme: url)
        origin = f"http://127.0.0.1:{server.server_port}"

        async def load(path):
            target = await cloud_browser.operate_browser("fixture", origin + path)
            await asyncio.sleep(0.2)
            return target

        async def observe(target):
            result = await cloud_browser.operate_browser("fixture", origin, {"id": "read", "tool": "observe_page"}, target)
            for _ in range(6):
                if result["state"] != "stale":
                    break
                await asyncio.sleep(0.15)
                result = await cloud_browser.operate_browser("fixture", origin, {"id": "read", "tool": "observe_page"}, target)
            return result

        async def click(target, observation, label):
            controls = [ControlEvidence.model_validate(entry) for entry in observation["controls"]]
            for control in controls:
                control.action_class = classify(control)
            action = next(control for control in controls if control.label == label)
            context = {"at": datetime.now(UTC).isoformat(), "path": observation["page"]["path"],
                       "controls": [control.model_dump() for control in controls]}
            command, denied = browser_command({"pageContext": context}, {"id": "click", "tool": "click_element", "element": action.id})
            if denied:
                return denied
            result = await cloud_browser.operate_browser("fixture", origin, command, target)
            return result["state"]

        async def user_interaction(target, expression):
            cdp = await cloud_browser.browser_connection("fixture")
            session = (await cdp.command("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
            await cdp.command("Runtime.evaluate", {"expression": expression}, session)

        target = await load("/direct.html")
        direct = await observe(target)
        details = discover([FieldEvidence.model_validate(fact) for fact in direct["facts"]],
                           direct["observation_id"], origin=origin, offers=direct["offers"])
        assert details["fields"]["plan_name"]["display"] == "Starter"
        assert details["fields"]["price"]["raw"] == "GBP 12.99"
        assert details["fields"]["next_renewal"]["display"] == "2027-01-15"
        assert "private-fixture-marker" not in str(direct)
        assert await click(target, direct, "Cancel subscription") == "blocked"

        target = await load("/login.html")
        sign_in = await observe(target)
        assert sign_in == {"state": "auth"}
        # Use the same target and browser session for the simulated customer sign-in.
        await user_interaction(target, "document.querySelector('input').value = 'dummy'; document.querySelector('form').requestSubmit()")
        await asyncio.sleep(0.2)
        account = await observe(target)
        assert await click(target, account, "Account menu") == "ok"
        expanded = await observe(target)
        assert expanded["observation_id"] != account["observation_id"]
        assert await click(target, expanded, "Manage subscription") == "ok"
        assert (await observe(target))["page"]["title"] == "Subscription settings"

        target = await load("/retention.html")
        modal = await observe(target)
        assert await click(target, modal, "Dismiss") == "ok"
        settings = await observe(target)
        assert await click(target, settings, "Billing tab") == "ok"
        retention = await observe(target)
        assert any("Save 50%" in line for line in retention["offers"])
        assert await click(target, retention, "Accept offer") == "blocked"
        assert await click(target, retention, "Confirm cancellation") == "blocked"
        assert not retention["evidence"]
        await user_interaction(target, "document.querySelector('#billing > button').click()")
        receipt = await observe(target)
        assert evidence_outcome("https://billing.example.com", receipt["evidence"])[0] == "renewal_disabled"

        target = await load("/spa.html")
        spa = await observe(target)
        assert await click(target, spa, "Close sidebar") == "ok"
        assert await click(target, spa, "Open profile menu") == "stale"
        profile = await observe(target)
        assert await click(target, profile, "Open profile menu") == "ok"
        menu = await observe(target)
        assert await click(target, menu, "Settings") == "ok"
        settings = await observe(target)
        assert settings["page"]["path"] != menu["page"]["path"]
        assert await click(target, settings, "Billing") == "ok"
        billing = await observe(target)
        for label in ("Delete account", "Update payment method", "Turn off auto-renew", "Continue"):
            assert await click(target, billing, label) == "blocked"
    finally:
        await cloud_browser.close_connections()
        browser.terminate()
        browser.wait(timeout=15)
        server.shutdown()
        server.server_close()

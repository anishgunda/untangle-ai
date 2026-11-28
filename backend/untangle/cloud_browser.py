"""Private Browserbase sessions and narrowly scoped Chromium actions."""
import asyncio
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException
from websockets.protocol import State

from .config import settings
from .errors import ApiError

ROOT = "https://api.browserbase.com/v1/sessions"
INSPECT = Path(__file__).with_name("provider_page.js").read_text(encoding="utf-8")
LIFETIME = 900
connections: dict[str, tuple["DevTools", asyncio.TimerHandle]] = {}


def browser_url(value, scheme):
    try:
        url = urlsplit(value)
    except (ValueError, TypeError, AttributeError):
        url = None
    if (not url or url.scheme != scheme or url.username is not None or url.password is not None
            or not url.hostname or not url.hostname.endswith(".browserbase.com")):
        raise ApiError(502, "browser_link", "The browser service did not return a valid session link.")
    return value


async def browser_request(method, suffix="", body=None, *, shape=dict):
    config = settings()
    if not config.cloud_browser_ready:
        raise ApiError(503, "browser_configuration", "The in-app browser is not configured.")
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
            response = await client.request(method, ROOT + suffix, json=body,
                                            headers={"X-BB-API-Key": config.browserbase_api_key})
        if response.status_code in (401, 403):
            raise ApiError(503, "browser_configuration", "The browser service could not authorize this project.")
        if response.status_code == 429:
            raise ApiError(429, "browser_limit", "The browser service is at capacity. Try again shortly.")
        if not response.is_success:
            raise ApiError(502, "browser_request", "The browser service could not complete the request.")
        data = response.json()
        if isinstance(data, shape):
            return data
    except (httpx.RequestError, ValueError):
        pass
    raise ApiError(502, "browser_request", "The browser service could not complete the request.")


async def check_access():
    await browser_request("GET", "?status=RUNNING", shape=list)


def provider_origin(url):
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}"


class DevTools:
    def __init__(self, socket):
        self.socket = socket
        self.counter = 0

    async def command(self, method, params=None, session=None):
        self.counter += 1
        message = {"id": self.counter, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        await self.socket.send(json.dumps(message))
        async for response in self.socket:
            payload = json.loads(response)
            if payload.get("id") == self.counter:
                if "error" in payload:
                    raise ApiError(502, "browser_action", "The remote browser could not complete the action.")
                return payload.get("result", {})
        raise ApiError(502, "browser_disconnected", "The remote browser closed its connection.")


async def create_browser():
    value = await browser_request("POST", body={
        "projectId": settings().browserbase_project_id, "timeout": LIFETIME,
        "browserSettings": {
            "recordSession": False, "logSession": False, "solveCaptchas": False,
            "viewport": {"width": 1160, "height": 760},
        },
    })
    try:
        return str(UUID(value["id"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ApiError(502, "browser_response", "The browser service did not return a session ID.") from None


async def release_browser(browser_id):
    try:
        await browser_request("POST", "/" + browser_id, {
            "projectId": settings().browserbase_project_id, "status": "REQUEST_RELEASE",
        })
    finally:
        await disconnect_browser(browser_id)


async def preview_url(browser_id):
    data = await browser_request("GET", "/" + browser_id + "/debug")
    return browser_url(data.get("debuggerFullscreenUrl") or data.get("debuggerUrl"), "https")


async def disconnect_browser(browser_id):
    connection = connections.pop(browser_id, None)
    if connection:
        cdp, timer = connection
        timer.cancel()
        await cdp.socket.close()


async def close_connections():
    await asyncio.gather(*(disconnect_browser(browser_id) for browser_id in tuple(connections)))


async def browser_connection(browser_id) -> DevTools:
    active = connections.get(browser_id)
    if active and active[0].socket.state is State.OPEN:
        return active[0]
    if active:
        await disconnect_browser(browser_id)
    details = await browser_request("GET", "/" + browser_id)
    if details.get("status") in {"ERROR", "TIMED_OUT", "COMPLETED"}:
        raise ApiError(409, "browser_closed", "The remote browser ended. Stop this task and start a new one.")
    endpoint = browser_url(details.get("connectUrl"), "wss")
    socket: ClientConnection = await connect(endpoint, open_timeout=6, close_timeout=1, max_size=2**20)
    loop = asyncio.get_running_loop()
    expiry = loop.call_later(LIFETIME, lambda: loop.create_task(disconnect_browser(browser_id)))
    cdp = DevTools(socket)
    connections[browser_id] = (cdp, expiry)
    return cdp


async def operate_browser(browser_id, url, command=None, target_id=None):
    try:
        async with asyncio.timeout(16):
            cdp = await browser_connection(browser_id)
            if command is None:
                targets = (await cdp.command("Target.getTargets"))["targetInfos"]
                target_id = next((target["targetId"] for target in targets if target["type"] == "page"), None)
                if not target_id:
                    raise ApiError(502, "browser_page", "The remote browser did not open a tab.")
            attached = (await cdp.command("Target.attachToTarget", {"targetId": target_id, "flatten": True}))["sessionId"]
            if command is None or command["tool"] == "open_billing":
                navigation = await cdp.command("Page.navigate", {"url": url}, attached)
                if navigation.get("errorText"):
                    raise ApiError(502, "browser_navigation", "The remote browser could not open the provider page.")
                return target_id
            frame = (await cdp.command("Page.getFrameTree", session=attached))["frameTree"]["frame"]
            if frame["url"] == "about:blank":
                return {"state": "stale"}
            if provider_origin(frame["url"]) != provider_origin(url):
                current = urlsplit(frame["url"])
                expected = urlsplit(url).hostname or ""
                family = re.sub(r"^(?:www|account|billing|app)\.", "", expected)
                host = current.hostname or ""
                same_family = "." in family and (host == family or host.endswith("." + family))
                auth_path = re.search(r"(?:^|/)(?:login|sign[-_]?in|auth|oauth2?|authorize|sso|challenge)(?:[./_-]|$)", current.path, re.I)
                identity_host = host in {"accounts.google.com", "login.microsoftonline.com", "appleid.apple.com"}
                if current.scheme == "https" and identity_host:
                    history = await cdp.command("Page.getNavigationHistory", session=attached)
                    entries = history.get("entries", [])[:history.get("currentIndex", 0) + 1]
                    approved = provider_origin(url)
                    if any(provider_origin(entry.get(key, "")) == approved
                           for entry in entries[-3:] for key in ("url", "userTypedURL")):
                        return {"state": "auth", "reason": "auth_redirect"}
                if current.scheme == "https" and same_family and auth_path:
                    return {"state": "auth", "reason": "auth_redirect"}
                if current.scheme == "https" and same_family:
                    return {"state": "auth", "reason": "billing_redirect"}
                return {"state": "auth", "reason": "outside_provider"}
            path_key = hashlib.sha256(frame["url"].encode()).hexdigest()
            if command.get("expectedPath") is not None and command["expectedPath"] != path_key:
                return {"state": "stale"}
            world = await cdp.command("Page.createIsolatedWorld", {
                "frameId": frame["id"], "worldName": "untangle-provider",
            }, attached)
            args = json.dumps([provider_origin(url), command])
            answer = await cdp.command("Runtime.evaluate", {
                "contextId": world["executionContextId"],
                "expression": "(() => {" + INSPECT + "\nreturn inspectProvider(..." + args + ");})()",
                "returnByValue": True,
            }, attached)
            value = answer.get("result", {}).get("value")
            if isinstance(value, dict) and isinstance(value.get("page"), dict):
                value["page"]["path"] = path_key
            if isinstance(value, dict) and (destination := value.pop("nextUrl", None)):
                candidate = urlsplit(destination)
                if (command["tool"] != "click_element" or provider_origin(destination) != provider_origin(url)
                        or candidate.username is not None or candidate.password is not None or candidate.query or candidate.fragment):
                    return {"state": "blocked"}
                navigation = await cdp.command("Page.navigate", {"url": destination}, attached)
                if navigation.get("errorText"):
                    return {"state": "error"}
            return value if isinstance(value, dict) else {"state": "stale"}
    except (TimeoutError, OSError, WebSocketException, ValueError, KeyError):
        await disconnect_browser(browser_id)
        raise ApiError(502, "browser_disconnected", "The remote browser could not respond. Retry in a moment.") from None

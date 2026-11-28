"""Private Browserbase sessions and narrowly scoped Chromium actions."""
import asyncio
import hashlib
import json
import logging
import re
import socket
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException
from websockets.protocol import State

from .config import settings
from .errors import ApiError
from .provider_routes import public_route, scoped_url

ROOT = "https://api.browserbase.com/v1/sessions"
INSPECT = Path(__file__).with_name("provider_page.js").read_text(encoding="utf-8")
LIFETIME = 900
logger = logging.getLogger(__name__)
connections: dict[str, tuple["DevTools", asyncio.TimerHandle]] = {}


def browser_url(value, scheme):
    try:
        url = urlsplit(value)
    except (ValueError, TypeError, AttributeError):
        url = None
    if (not url or url.scheme != scheme or url.username is not None or url.password is not None
            or not url.hostname or not (url.hostname.endswith(".browserbase.com") or (scheme == "https" and url.hostname == "browserbase.com"))):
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
        if not response.is_success:
            operation = "preview" if suffix.endswith("/debug") else "create" if method == "POST" and not suffix else "session"
            logger.warning("Browserbase %s returned HTTP %s", operation, response.status_code)
        if response.status_code == 402:
            raise ApiError(503, "browser_quota", "Browserbase has run out of browser usage for this project. Check the project's usage and billing.")
        if response.status_code in (401, 403):
            raise ApiError(503, "browser_configuration", "The browser service could not authorize this project.")
        if response.status_code in (409, 429) and (not suffix or response.status_code == 429):
            raise ApiError(429, "browser_limit", "Browserbase is at capacity. Stop an unused live cancellation or retry shortly.")
        if response.status_code in (404, 410) and method == "GET" and suffix.startswith("/"):
            if suffix.endswith("/debug"):
                raise ApiError(503, "preview_pending", "The live preview is not ready or the session has ended. Retry the preview, or start a new cancellation if it has expired.")
            raise ApiError(409, "browser_closed", "The remote browser ended. Start a new cancellation.")
        if response.status_code in (400, 422) and method == "POST" and not suffix:
            raise ApiError(503, "browser_session_options", "Browserbase rejected the project or session settings. Check the project's configuration.")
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
    authority = parsed.netloc
    if parsed.port is not None and parsed.port == {"https": 443, "http": 80}.get(parsed.scheme):
        authority = authority.rsplit(":", 1)[0]
    return f"{parsed.scheme}://{authority}"


AUTH_PATH = re.compile(r"(?:^|[/._-])(?:login|log[-_]?in|signin|sign[-_]?in|auth|oauth2?|authorize|sso|saml2?|challenge|mfa)(?:[/._-]|$)", re.I)
AUTH_HOST = re.compile(r"^(?:auth|login|sso|id|identity|signin|secure|accounts)[.-]", re.I)
PROVIDER_PREFIX = re.compile(r"^(?:www|accounts?|billing|app|members?)\.")
IDENTITY_HOSTS = {"accounts.google.com", "login.microsoftonline.com", "appleid.apple.com"}


def same_provider(host, expected):
    family = PROVIDER_PREFIX.sub("", expected)
    return "." in family and (host == family or host.endswith("." + family))


def is_auth_redirect(value, provider, entries):
    url = urlsplit(value)
    host, expected = url.hostname or "", urlsplit(provider).hostname or ""
    if url.scheme != "https" or not host or url.username is not None or url.password is not None:
        return False
    query = parse_qs(url.query, max_num_fields=100) if url.query.count("&") < 100 else {}
    callbacks = [callback for key in ("redirect_uri", "return_to", "returnUrl") for callback in query.get(key, [])]
    callback_matches = False
    for callback in callbacks:
        try:
            callback_matches |= provider_origin(callback) == provider_origin(provider)
        except ValueError:
            continue
    oauth = bool({"client_id", "redirect_uri"} <= query.keys() or {"SAMLRequest", "RelayState"} <= query.keys())
    auth_surface = host in IDENTITY_HOSTS or AUTH_HOST.search(host) or AUTH_PATH.search(url.path) or oauth
    if auth_surface and same_provider(host, expected):
        return True
    # Follow the contiguous auth portion of this tab's history. Stop at unrelated navigation.
    for entry in reversed(entries[-16:]):
        if any(provider_origin(entry.get(key, "")) == provider_origin(provider) for key in ("url", "userTypedURL")):
            return bool(auth_surface or callback_matches)
        previous = urlsplit(entry.get("url", ""))
        if previous.hostname == host and AUTH_PATH.search(previous.path):
            auth_surface = True
        if (previous.hostname != host and previous.hostname not in IDENTITY_HOSTS
                and not AUTH_HOST.search(previous.hostname or "") and not AUTH_PATH.search(previous.path)):
            break
    return False


async def resolves_publicly(url):
    try:
        async with asyncio.timeout(2):
            addresses = await asyncio.get_running_loop().getaddrinfo(urlsplit(url).hostname, 443, type=socket.SOCK_STREAM)
        return bool(addresses) and all(ip_address(entry[4][0]).is_global for entry in addresses)
    except (TimeoutError, OSError, ValueError):
        return False


async def navigate(cdp, session, url):
    result = await cdp.command("Page.navigate", {"url": url}, session)
    if result.get("errorText"):
        return "error"
    if loader := result.get("loaderId"):
        for delay in (0, 0.05, 0.1, 0.2, 0.35, 0.6):
            if delay:
                await asyncio.sleep(delay)
            frame = (await cdp.command("Page.getFrameTree", session=session))["frameTree"]["frame"]
            if frame.get("loaderId") == loader:
                return "ok"
        return "stale"
    return "ok"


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
    payload = {
        "projectId": settings().browserbase_project_id, "timeout": LIFETIME,
        "browserSettings": {
            "recordSession": False, "logSession": False, "solveCaptchas": False,
            "viewport": {"width": 1160, "height": 760},
        },
    }
    try:
        value = await browser_request("POST", body=payload)
    except ApiError as error:
        if error.code != "browser_session_options":
            raise
        # A project can enforce a shorter default duration.
        del payload["timeout"]
        value = await browser_request("POST", body=payload)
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


async def preview_url(browser_id, target_id):
    data = await browser_request("GET", "/" + browser_id + "/debug")
    pages = data.get("pages") or []
    page = next((page for page in pages if page.get("id") == target_id), {})
    for source in (page, data):
        for key in ("debuggerFullscreenUrl", "debuggerUrl"):
            if source.get(key):
                return browser_url(source[key], "https")
    raise ApiError(503, "preview_pending", "The browser is still preparing its live preview. Retry in a moment.")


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
                if await navigate(cdp, attached, url) == "error":
                    raise ApiError(502, "browser_navigation", "The remote browser could not open the provider page.")
                return target_id
            frame = (await cdp.command("Page.getFrameTree", session=attached))["frameTree"]["frame"]
            if frame["url"] == "about:blank":
                return {"state": "stale"}
            if provider_origin(frame["url"]) != provider_origin(url):
                current = urlsplit(frame["url"])
                if current.scheme == "https":
                    history = await cdp.command("Page.getNavigationHistory", session=attached)
                    entries = history.get("entries", [])[:history.get("currentIndex", -1) + 1]
                    if is_auth_redirect(frame["url"], url, entries):
                        return {"state": "auth", "reason": "auth_redirect"}
                    if same_provider(current.hostname or "", urlsplit(url).hostname or ""):
                        return {"state": "auth", "reason": "billing_redirect"}
                return {"state": "auth", "reason": "outside_provider"}
            if command["tool"] == "navigate_to_url":
                # A direct URL must still be an eligible link in the current live DOM.
                destination = scoped_url(command.get("url"), url)
                if not destination or not await resolves_publicly(destination):
                    return {"state": "blocked", "reason": "unsafe_url"}
                command = command | {"tool": "click_element", "directUrl": destination}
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
                "awaitPromise": True,
            }, attached)
            value = answer.get("result", {}).get("value")
            if isinstance(value, dict) and isinstance(value.get("page"), dict):
                value["page"]["path"] = path_key
                public = public_route(frame["url"], url)
                display = provider_origin(url) + urlsplit(frame["url"]).path
                value["page"]["url"] = public_route(display, url) or provider_origin(url) + "/"
                value["page"]["public_route"] = public
            if isinstance(value, dict) and (destination := value.pop("nextUrl", None)):
                candidate = urlsplit(destination)
                if (command["tool"] != "click_element" or provider_origin(destination) != provider_origin(url)
                        or candidate.username is not None or candidate.password is not None or candidate.query or candidate.fragment
                        or (command.get("directUrl") and scoped_url(destination, url) != command["directUrl"])):
                    return {"state": "blocked"}
                if (state := await navigate(cdp, attached, destination)) != "ok":
                    return {"state": state}
            return value if isinstance(value, dict) else {"state": "stale"}
    except (TimeoutError, OSError, WebSocketException, ValueError, KeyError):
        await disconnect_browser(browser_id)
        raise ApiError(502, "browser_disconnected", "The remote browser could not respond. Retry in a moment.") from None

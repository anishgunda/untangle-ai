from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import ApiError
from .security import same_origin

PRIVATE_HEADERS = {"Cache-Control": "private, no-store"}
WEBHOOK_PATH = "/api/v1/webhooks/clerk"


def error_response(error: ApiError) -> JSONResponse:
    return JSONResponse({"error": {"code": error.code, "message": str(error)}},
                        status_code=error.status, headers={**PRIVATE_HEADERS, **error.headers})


class RequestGuards:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/v1/") or scope["method"] not in {"POST", "PATCH", "DELETE", "PUT"}:
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        try:
            webhook = request.url.path == WEBHOOK_PATH
            if not webhook:
                same_origin(request)
            limit = 65536 if webhook else 16384
            if scope["path"] == "/api/v1/live-cancellations/receipt":
                limit = 4 * 1024 * 1024
            elif scope["path"].startswith("/api/v1/live-cancellations/"):
                limit = 65536
            declared = request.headers.get("content-length")
            if declared and (not declared.isdecimal() or int(declared) > limit):
                raise ApiError(413, "body_too_large", "Request body is too large.")
            data = bytearray()
            while True:
                chunk = await receive()
                if chunk["type"] == "http.disconnect":
                    return
                data.extend(chunk.get("body", b""))
                if len(data) > limit:
                    raise ApiError(413, "body_too_large", "Request body is too large.")
                if not chunk.get("more_body"):
                    break
        except ApiError as error:
            await error_response(error)(scope, receive, send)
            return

        first = True

        async def bounded_receive() -> Message:
            nonlocal first
            if first:
                first = False
                return {"type": "http.request", "body": bytes(data), "more_body": False}
            return await receive()

        await self.app(scope, bounded_receive, send)

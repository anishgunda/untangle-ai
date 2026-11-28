"""Optional public billing-channel resolution and private, transient receipt extraction."""
import asyncio
import json
from importlib.util import find_spec

import httpx
from fastapi import Request
from pydantic import Field

from .config import settings
from .errors import ApiError
from .live_browser import Viewer, router
from .schemas import Input
from .security import throttle

PLAY = "https://play.google.com/store/account/subscriptions"
SOURCE = "https://support.google.com/googleplay/answer/7018481"
DIRECT = {"spotify": "https://www.spotify.com/account/", "grammarly": "https://account.grammarly.com/subscription"}
FIXTURES = {"video plus": "video", "design pro": "design", "music": "music", "cloud backups": "backups"}


class Route(Input):
    provider: str = Field(min_length=1, max_length=80)
    channel: str = Field(default="direct", max_length=40)


@router.post("/route")
async def resolve_route(owner: Viewer, body: Route):
    await throttle(f"billing-route:{owner.id}", 60, 60)
    name = body.provider.strip().casefold()
    if settings().live_browser_local_fixture and name in FIXTURES and body.channel == "fixture":
        return {"data": {"url": "http://127.0.0.1:4173/" + FIXTURES[name] + "/account", "source": "Controlled fixture"}}
    if body.channel == "direct":
        return {"data": {"url": DIRECT.get(name), "source": "Direct billing"}}
    if body.channel not in ("google_play", "partner_lookup"):
        return {"data": {"url": None, "source": "Enter the biller's management page"}}
    # Only public catalog names can enter shared graph queries. The user identifies the biller.
    source = "Google Play Help"
    graph_match = False
    config = settings()
    if config.cognee_api_key and name in DIRECT:
        try:
            async with httpx.AsyncClient(timeout=6) as client:
                reply = await client.post("https://api.cognee.ai/api/v1/search",
                    headers={"X-Api-Key": config.cognee_api_key}, json={"query": f"Trace the public relationship from {name} to a partner that bills for this service and its subscription management portal. Return the portal and official source URL. The customer must confirm the biller.",
                    "search_type": "GRAPH_COMPLETION", "datasets": [config.cognee_dataset]})
                reply.raise_for_status()
                answer = json.dumps(reply.json())
                if PLAY in answer and SOURCE in answer:
                    graph_match = True
                    source = "Cognee · Google Play Help"
        except (ValueError, httpx.HTTPError):
            source = "Google Play Help · Cognee unavailable"
    if body.channel == "partner_lookup" and not graph_match:
        return {"data": {"url": None, "source": "No sourced partner match from Cognee. Choose the biller on your receipt or enter its management URL."}}
    return {"data": {"url": PLAY, "requiresConfirmation": body.channel == "partner_lookup", "source": source, "sourceUrl": SOURCE, "verifiedDate": "2026-11-28"}}


def receipt_fields(result):
    docs = result.get("ExpenseDocuments", [])
    if len(docs) != 1:
        raise ApiError(422, "one_receipt", "Choose one receipt so you can confirm its merchant.")
    fields = {f.get("Type", {}).get("Text"): f for f in docs[0].get("SummaryFields", [])}
    def value(f):
        return f.get("ValueDetection", {}).get("Text", "")[:120]
    total = fields.get("TOTAL", {})
    lines = [value(f) for group in docs[0].get("LineItemGroups", []) for row in group.get("LineItems", [])
             for f in row.get("LineItemExpenseFields", []) if f.get("Type", {}).get("Text") == "ITEM"]
    return {"provider": value(fields.get("VENDOR_NAME", {})), "price": value(total),
            "currency": total.get("Currency", {}).get("Code", ""), "lines": lines[:6]}


def enabled():
    return bool(settings().textract_region and find_spec("boto3"))


@router.post("/receipt")
async def receipt(request: Request, owner: Viewer):
    if not enabled():
        raise ApiError(503, "receipt_unavailable", "AWS receipt import is unavailable. Enter the provider name below.")
    await throttle(f"receipt:{owner.id}", 6, 60)
    content = await request.body()
    if not content.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"%PDF-")):
        raise ApiError(422, "receipt_format", "Choose a PNG, JPEG or single-page PDF receipt.")
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
    def extract():
        return boto3.client("textract", region_name=settings().textract_region).analyze_expense(Document={"Bytes": content})
    try:
        return {"data": receipt_fields(await asyncio.to_thread(extract))}
    except (BotoCoreError, ClientError):
        raise ApiError(503, "receipt_unavailable", "AWS could not read this receipt. Enter or correct the provider manually.") from None

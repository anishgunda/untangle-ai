"""Observation schemas, action policy and evidence-backed discovery."""
import hashlib
import json
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

ActionClass = Literal["READ_ONLY", "NAVIGATION", "LOCAL_UI_STATE", "ACCOUNT_MUTATION",
                      "FINAL_CANCELLATION", "AUTHENTICATION", "UNKNOWN"]
SAFE_ACTIONS = {"NAVIGATION", "LOCAL_UI_STATE"}
FINAL = re.compile(r"\b(?:cancel|end|terminate|unsubscribe|stop renewal|turn off|disable)\b", re.I)
MUTATION = re.compile(r"\b(?:delete|remove|buy|purchase|checkout|accept|agree|subscribe|upgrade|downgrade|reactivate|save|pay|change|update)\b", re.I)
LOGIN = re.compile(r"\b(?:sign[ -]?in|log[ -]?in|authenticate|verify identity|password|security check)\b", re.I)
NAVIGATION = re.compile(r"\b(?:account|settings|membership|subscription|billing|plans?|benefits|help|cancellation)\b", re.I)
INFO_ROUTE = re.compile(r"(?:^|/)(?:cancellation|renewal)[-_/](?:options|settings|terms|policy|details|overview|help)/?$", re.I)


class Page(BaseModel):
    origin: str = Field(max_length=280)
    path: str = Field(max_length=240)
    title: str = Field(default="", max_length=140)
    url: str | None = Field(default=None, max_length=300)
    public_route: str | None = Field(default=None, max_length=300, exclude=True)
    navigation_state: Literal["PROVIDER_PAGE", "AUTHENTICATION_REQUIRED", "AUTHENTICATION_IN_PROGRESS",
                              "AUTHENTICATED", "UNEXPECTED_EXTERNAL_PAGE"] = "PROVIDER_PAGE"
    account_visible: bool = Field(default=False, exclude=True)


class ControlEvidence(BaseModel):
    id: str = Field(pattern=r"^[a-f0-9-]{36}:\d{1,2}$")
    label: str = Field(max_length=160)
    role: Literal["link", "button", "tab", "menuitem", "summary"]
    kind: Literal["link", "expand", "tab", "dismiss", "unknown"]
    destination: str = Field(default="", max_length=240)
    context: str = Field(default="", max_length=240)
    action_class: ActionClass = "UNKNOWN"


class FieldEvidence(BaseModel):
    label: str = Field(max_length=90)
    value: str = Field(max_length=180)


def classify(control: ControlEvidence) -> ActionClass:
    words = f"{control.label} {control.context} {re.sub(r'[/_-]', ' ', control.destination)}"
    if LOGIN.search(words):
        return "AUTHENTICATION"
    if (control.kind == "link" and control.role == "link" and INFO_ROUTE.search(control.destination)
            and re.fullmatch(r"(?:cancel subscription|cancellation options|cancellation settings|renewal settings)", control.label, re.I)):
        return "NAVIGATION"
    if FINAL.search(words):
        return "FINAL_CANCELLATION"
    if MUTATION.search(words):
        return "ACCOUNT_MUTATION"
    if control.kind == "link" and control.role == "link" and NAVIGATION.search(words):
        if re.fullmatch(r"(?:/[A-Za-z0-9][A-Za-z0-9._-]*)+/?", control.destination):
            return "NAVIGATION"
    if control.kind == "expand" and control.role in ("button", "summary") and NAVIGATION.search(words):
        return "LOCAL_UI_STATE"
    if control.kind == "tab" and control.role == "tab" and NAVIGATION.search(words):
        return "LOCAL_UI_STATE"
    if control.kind == "dismiss" and re.fullmatch(r"close|dismiss|got it|close dialog", control.label, re.I):
        return "LOCAL_UI_STATE"
    return "UNKNOWN"


FIELDS = {
    "plan_name": r"(?:current |subscription )?plan(?: name)?|membership plan",
    "subscription_status": r"(?:subscription |membership |plan )?status",
    "price": r"(?:recurring |regular |standard |subscription |plan )?price|billing amount|amount per (?:month|year)",
    "billing_frequency": r"billing (?:cycle|frequency|period)|renewal frequency",
    "next_renewal": r"next (?:billing|renewal)(?: date)?|renews on|next payment date",
    "auto_renew": r"auto[ -]?renew(?:al)?|automatic renewal",
    "cancellation_terms": r"cancellation (?:terms|policy|fee|fees|conditions)|early termination fee",
}
PRICE = re.compile(r"(?:(USD|GBP|EUR|CAD|AUD|INR|JPY|CHF|NZD)\s*|([£€₹¥$]))\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)\b(?![.,]\d)", re.I)


def discover(facts, observation_id, *, origin, offers):
    observed = {}
    for fact in facts:
        if not fact.value or "[redacted]" in fact.value:
            continue
        for key, pattern in FIELDS.items():
            if key in observed or not re.fullmatch(pattern, fact.label.strip().rstrip(":"), re.I):
                continue
            raw = fact.value
            if key == "price" and re.search(r"\b(?:offer|promo|discount|introductory|trial)\b", raw, re.I):
                continue
            field = {"raw": raw, "display": raw, "source_observation": observation_id, "evidence_status": "observed"}
            observed[key] = field
            if key == "price" and (match := PRICE.search(raw)):
                code, symbol, amount = match.groups()
                try:
                    field["display"] = str(Decimal(amount.replace(",", "")))
                except InvalidOperation:
                    pass
                currency = code.upper() if code else {"£": "GBP", "€": "EUR", "₹": "INR", "¥": "JPY"}.get(symbol)
                if currency:
                    observed["currency"] = dict(field, raw=code or symbol, display=currency)
    return {
        "provider": url_hostname(origin),
        "fields": observed,
        "retention_offers": [{"raw": line, "source_observation": observation_id} for line in offers],
    }


def url_hostname(origin):
    return urlsplit(origin).hostname or ""


def fingerprint(page, lines, controls, facts):
    source = [page.origin, page.path, page.title, lines,
              [(control.label, control.role, control.kind, control.destination, control.context) for control in controls],
              [(fact.label, fact.value) for fact in facts]]
    return hashlib.sha256(json.dumps(source, ensure_ascii=False).encode()).hexdigest()


def fresh(snapshot):
    try:
        return (datetime.now(UTC) - datetime.fromisoformat(snapshot["at"])).total_seconds() <= 75
    except (KeyError, TypeError, ValueError):
        return False

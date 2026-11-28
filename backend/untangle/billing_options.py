"""Convert observed provider terms to a comparable proposal. All amounts use minor units."""
import re
from decimal import Decimal
from .records import PER_YEAR

MONEY = re.compile(r"(GBP|EUR|USD|£|€)\s*(\d{1,7}(?:\.\d{1,2})?)(?:\s*(?:/|per )\s*(month|year|week|quarter))?", re.I)
CYCLE = {"week": "weekly", "month": "monthly", "quarter": "quarterly", "year": "yearly"}


def amount(value, cycle):
    match = MONEY.fullmatch(value.strip())
    if not match:
        return None
    unit, number, period = match.groups()
    frequency = CYCLE.get((period or "").lower(), cycle.strip().lower())
    if frequency not in PER_YEAR:
        return None
    minor = int(Decimal(number) * 100)
    return {"minor": minor, "cycle": frequency, "currency": {"£": "GBP", "€": "EUR"}.get(unit, unit.upper()),
            "annualMinor": minor * PER_YEAR[frequency]}


def proposal(discovery, controls):
    fields = (discovery or {}).get("fields", {})
    def value(key):
        return fields.get(key, {}).get("raw", "")
    current = amount(value("price"), value("billing_frequency"))
    if not current or not value("plan_name") or value("subscription_status").lower() != "active":
        return None
    lower = amount(value("lower_price"), "")
    downgrade = any("downgrade" in x["label"].lower() for x in controls)
    offer = not downgrade and any(re.search(r"\baccept\b.*\boffer\b", x["label"], re.I) for x in controls)
    if downgrade:
        if not (lower and lower["currency"] == current["currency"] and lower["annualMinor"] < current["annualMinor"]
                and all(value(k) for k in ("lower_tier", "feature_loss", "effective_date", "commitment"))):
            return None
    elif offer:
        promotional = amount(value("offer_price"), "")
        after = amount(value("regular_price_after_offer"), "")
        if not (promotional and after and promotional["currency"] == current["currency"] == after["currency"]
                and after["annualMinor"] <= current["annualMinor"] and promotional["annualMinor"] < current["annualMinor"]
                and all(value(k) for k in ("offer_name", "offer_duration", "offer_terms", "effective_date", "offer_commitment"))):
            return None
        lower = after
    elif not any(x["action_class"] == "FINAL_CANCELLATION" for x in controls) or not value("cancellation_terms"):
        return None
    return {"kind": "downgrade" if downgrade else "offer" if offer else "cancel", "plan": value("plan_name"),
            "current": current, "next": lower if downgrade or offer else None, "tier": value("lower_tier") if downgrade else value("offer_name") if offer else "",
            "promotion": (f'{value("offer_price")} for {value("offer_duration")} then {value("regular_price_after_offer")}') if offer else "",
            "loss": value("feature_loss") if downgrade else value("offer_terms") if offer else value("cancellation_terms"),
            "effective": value("effective_date"), "commitment": value("offer_commitment") if offer else value("commitment"),
            "renewal": value("next_renewal"), "account": value("account_alias"),
            "offers": [x["raw"] for x in (discovery or {}).get("retention_offers", [])],
            "evidence": {k: v["source_observation"] for k, v in fields.items()}}

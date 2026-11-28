from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .agent import AgentContext, get_provider, reconcile, selected_tasks
from .records import CATEGORIES, CURRENCIES, Record, annual_minor, list_activity, next_due, preferences, subscription_view, subscriptions
from .schemas import ActivityQuery
from .security import Owner, now


def active(rows: list[Record], currency: str) -> list[Record]:
    return [row for row in rows if row["currency"] == currency and row["status"] == "active"]


def overlaps(rows: list[Record]) -> list[Record]:
    return [row for category in CATEGORIES
            for row in sorted((row for row in rows if row["category"] == category), key=annual_minor, reverse=True)[1:]]


def totals(rows: list[Record], currency: str) -> dict:
    selected = active(rows, currency)
    annual = sum(map(annual_minor, selected))
    return {"currency": currency, "activeCount": len(selected), "yearly": annual / 100, "monthly": annual / 1200,
            "potential": sum(map(annual_minor, overlaps(selected))) / 100}


async def current_rows(db: AsyncSession, owner: Owner) -> list[Record]:
    await reconcile(AgentContext(db, owner), get_provider())
    return await subscriptions(db, owner)


async def history(db: AsyncSession, owner: Owner, currency: str) -> list[dict]:
    query = text("""
        WITH months AS (
          SELECT month::timestamp AS month, LEAST(month + interval '1 month', clock_timestamp() AT TIME ZONE 'UTC') AS cutoff
          FROM generate_series(
            date_trunc('month', clock_timestamp() AT TIME ZONE 'UTC') - interval '5 months',
            date_trunc('month', clock_timestamp() AT TIME ZONE 'UTC'), interval '1 month'
          ) AS t(month)
        )
        SELECT m.month, COALESCE(SUM(CASE WHEN r.status = 'active' AND r.currency = CAST(:currency AS untangle."Currency")
            THEN r."amountMinor"::bigint * CASE r."billingCycle" WHEN 'weekly' THEN 52
                 WHEN 'monthly' THEN 12 WHEN 'quarterly' THEN 4 ELSE 1 END ELSE 0 END), 0)::bigint AS "annualMinor"
        FROM months m
        JOIN LATERAL (
          SELECT DISTINCT ON ("subscriptionId") status, currency, "amountMinor", "billingCycle"
          FROM untangle."SubscriptionRevision"
          WHERE "workspaceId" = CAST(:owner AS uuid) AND "recordedAt" < m.cutoff
          ORDER BY "subscriptionId", "recordedAt" DESC, id DESC
        ) r ON TRUE
        WHERE EXISTS (
          SELECT 1 FROM untangle."SubscriptionRevision" first
          WHERE first."workspaceId" = CAST(:owner AS uuid) AND first.currency = CAST(:currency AS untangle."Currency")
            AND first."recordedAt" < m.cutoff
        )
        GROUP BY m.month ORDER BY m.month
    """)
    rows = (await db.execute(query, {"owner": owner.id, "currency": currency})).mappings()
    return [{"month": row["month"].strftime("%b"), "spend": ((row["annualMinor"] + 6) // 12) / 100} for row in rows]


async def avoided_forecast(db: AsyncSession, owner: Owner, currency: str, *, simulated: bool) -> float:
    query = text("""
        SELECT COALESCE(SUM(("metadata"->>'annualMinor')::bigint), 0)::bigint
        FROM untangle."ActivityEvent"
        WHERE "workspaceId" = CAST(:owner AS uuid) AND "eventType" = 'completed'
          AND "metadata"->>'simulated' = :simulated AND "metadata"->>'currency' = :currency
    """)
    return (await db.execute(query, {"owner": owner.id, "currency": currency,
                                    "simulated": str(simulated).lower()})).scalar_one() / 100


async def summary(db: AsyncSession, owner: Owner) -> dict:
    rows = await current_rows(db, owner)
    options = await preferences(db, owner)
    return {"defaultCurrency": options["currency"], "totals": [totals(rows, currency) for currency in CURRENCIES]}


async def spending(db: AsyncSession, owner: Owner, currency: str | None) -> dict:
    selected = currency or (await preferences(db, owner))["currency"]
    rows = active(await current_rows(db, owner), selected)
    categories = [
        {"name": name, "color": color, "amount": sum(annual_minor(row) for row in rows if row["category"] == name) / 1200}
        for name, color in CATEGORIES.items()
    ]
    return {"currency": selected, "categories": sorted((item for item in categories if item["amount"]), key=lambda item: -item["amount"]),
            "history": await history(db, owner, selected)}


async def renewals(db: AsyncSession, owner: Owner) -> list[dict]:
    today = now().date()
    limit = today + timedelta(days=30)
    due = []
    for row in await current_rows(db, owner):
        if row["status"] == "active" and row["autoRenew"]:
            date = next_due(row, today)
            if date <= limit:
                due.append({"item": subscription_view(row), "date": date})
    return sorted(due, key=lambda entry: entry["date"])


async def savings(db: AsyncSession, owner: Owner, currency: str | None) -> dict:
    selected = currency or (await preferences(db, owner))["currency"]
    rows = active(await current_rows(db, owner), selected)
    options = overlaps(rows)
    return {"currency": selected, "potential": sum(map(annual_minor, options)) / 100, "actualConfirmed": 0,
            "verifiedAvoidedAnnualForecast": await avoided_forecast(db, owner, selected, simulated=False),
            "opportunities": [{"item": subscription_view(row), "annual": annual_minor(row) / 100} for row in options],
            "simulatedAvoidedAnnualForecast": await avoided_forecast(db, owner, selected, simulated=True)}


async def workspace(db: AsyncSession, owner: Owner, identifier) -> dict:
    rows = await current_rows(db, owner)
    options = await preferences(db, owner)
    tasks = await selected_tasks(AgentContext(db, owner), get_provider(), identifier)
    currency = options["currency"]
    recent = await list_activity(db, owner, ActivityQuery(limit=8))
    detail = await list_activity(db, owner, ActivityQuery(limit=100), identifier) if identifier else {"items": []}
    return {
        "mode": owner.mode, "subscriptions": [subscription_view(row) for row in rows],
        "settings": options, "tasks": tasks, "activities": recent["items"], "subscriptionActivity": detail["items"],
        "summary": totals(rows, currency), "history": await history(db, owner, currency),
        "simulatedAvoidedAnnualForecast": await avoided_forecast(db, owner, currency, simulated=True),
        "verifiedAvoidedAnnualForecast": await avoided_forecast(db, owner, currency, simulated=False),
    }

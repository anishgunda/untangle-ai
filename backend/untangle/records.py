from calendar import monthrange
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .errors import ApiError, missing
from .models import ActivityEvent, RateLimitBucket, Subscription, SubscriptionRevision, User, UserSettings, WebhookReceipt, Workspace
from .schemas import ActivityQuery, Preferences, SubscriptionInput, SubscriptionPatch, SubscriptionQuery
from .security import DEMO_SECONDS, Owner, iso, now

PER_YEAR = {"weekly": 52, "monthly": 12, "quarterly": 4, "yearly": 1}
CURRENCIES = ("GBP", "USD", "EUR")
CATEGORIES = {"Entertainment": "#7566f5", "Productivity": "#a79af9", "Lifestyle": "#55c6ab", "Storage": "#7187ea", "Other": "#e4a765"}
Record = Mapping[str, Any]


def annual_minor(row: Record) -> int:
    return row["amountMinor"] * PER_YEAR[row["billingCycle"]]


def subscription_view(row: Record) -> dict:
    return {
        "id": row["id"], "provider": row["providerName"], "plan": row["planName"], "website": row["websiteUrl"] or "",
        "category": row["category"], "amount": row["amountMinor"] / 100, "currency": row["currency"],
        "cycle": row["billingCycle"], "nextBilling": row["nextBillingDate"], "reminder": str(row["reminderDays"] or ""),
        "notes": row["notes"] or "", "autoRenew": row["autoRenew"], "icon": row["icon"], "color": row["color"],
        "status": row["status"], "createdAt": iso(row["createdAt"]), "updatedAt": iso(row["updatedAt"]),
        "cancelledAt": iso(row["cancelledAt"]),
    }


def as_fields(value: SubscriptionInput) -> dict:
    return {
        "providerName": value.provider, "planName": value.plan, "websiteUrl": value.website or None, "category": value.category,
        "amountMinor": int(value.amount * 100), "currency": value.currency, "billingCycle": value.cycle,
        "nextBillingDate": date.fromisoformat(value.nextBilling), "reminderDays": int(value.reminder) if value.reminder else None,
        "notes": value.notes or None, "autoRenew": value.autoRenew, "icon": value.icon, "color": value.color,
    }


def add_months(start: date, months: int) -> date:
    year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
    return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1]))


def next_due(row: Record, today: date) -> date:
    date_due = row["nextBillingDate"]
    if not row["autoRenew"] or date_due >= today:
        return date_due
    cycle = row["billingCycle"]
    if cycle == "weekly":
        return date_due + timedelta(weeks=((today - date_due).days + 6) // 7)
    interval = {"monthly": 1, "quarterly": 3, "yearly": 12}[cycle]
    offset = ((today.year - date_due.year) * 12 + today.month - date_due.month) // interval * interval
    candidate = add_months(date_due, offset)
    return add_months(date_due, offset + interval) if candidate < today else candidate


def plan_filter(owner: Owner):
    return (Subscription.c.workspaceId == owner.id, Subscription.c.deletedAt.is_(None))


async def subscriptions(db: AsyncSession, owner: Owner) -> list[Record]:
    rows = await db.execute(select(Subscription).where(*plan_filter(owner))
                            .order_by(Subscription.c.createdAt.desc(), Subscription.c.id))
    return list(rows.mappings().all())


async def listed_subscriptions(db: AsyncSession, owner: Owner, query: SubscriptionQuery) -> dict:
    stmt = select(Subscription).where(*plan_filter(owner))
    for field in ("status", "category", "currency"):
        value = getattr(query, field)
        if value is not None:
            stmt = stmt.where(Subscription.c[field] == value)
    if query.q:
        stmt = stmt.where(Subscription.c.providerName.icontains(query.q, autoescape=True)
                          | Subscription.c.planName.icontains(query.q, autoescape=True))
    rows = list((await db.execute(stmt)).mappings().all())
    today = now().date()
    if query.sort == "cost":
        rows.sort(key=lambda row: (row["currency"], -annual_minor(row), row["id"]))
    elif query.sort == "name":
        rows.sort(key=lambda row: (row["providerName"].casefold(), row["id"]))
    else:
        rows.sort(key=lambda row: (row["status"] != "active", next_due(row, today), row["id"]))
    offset = (query.page - 1) * query.limit
    return {"items": [subscription_view(row) for row in rows[offset:offset + query.limit]],
            "total": len(rows), "page": query.page, "limit": query.limit}


async def get_subscription(db: AsyncSession, owner: Owner, identifier: UUID) -> Record:
    row = (await db.execute(select(Subscription).where(*plan_filter(owner), Subscription.c.id == identifier))).mappings().one_or_none()
    if row is None:
        raise missing("Subscription")
    return row


async def audit(db: AsyncSession, row: Record, event: str, detail: str, at=None, *, simulated: bool = True) -> None:
    metadata = {"simulated": simulated, "currency": row["currency"], "annualMinor": annual_minor(row)} if event == "completed" else None
    await db.execute(insert(ActivityEvent).values(workspaceId=row["workspaceId"], subscriptionId=row["id"], eventType=event,
                                                  title=row["providerName"], description=detail, metadata=metadata, createdAt=at or now()))


async def revision(db: AsyncSession, row: Record, at=None) -> None:
    await db.execute(insert(SubscriptionRevision).values(
        workspaceId=row["workspaceId"], subscriptionId=row["id"], status=None if row["deletedAt"] else row["status"],
        amountMinor=row["amountMinor"], currency=row["currency"], billingCycle=row["billingCycle"], recordedAt=at or now(),
    ))


async def create_subscription(db: AsyncSession, owner: Owner, value: SubscriptionInput) -> Record:
    count = (await db.execute(select(func.count()).select_from(Subscription).where(*plan_filter(owner)))).scalar_one()
    if count >= (40 if owner.mode == "demo" else 500):
        raise ApiError(409, "workspace_limit", "Your workspace has reached the subscription limit.")
    at = now()
    row = (await db.execute(insert(Subscription).values(workspaceId=owner.id, createdAt=at, updatedAt=at,
                                                        **as_fields(value)).returning(Subscription))).mappings().one()
    await revision(db, row, at)
    await audit(db, row, "added", "Subscription added", at)
    return row


async def update_subscription(db: AsyncSession, owner: Owner, identifier: UUID, value: SubscriptionPatch) -> Record:
    old = await get_subscription(db, owner, identifier)
    current = subscription_view(old)
    merged = {key: current[key] for key in SubscriptionInput.model_fields}
    merged["nextBilling"] = merged["nextBilling"].isoformat()
    merged.update(value.model_dump(exclude_unset=True))
    fields = as_fields(SubscriptionInput.model_validate(merged))
    fields["autoRenew"] = old["status"] == "active" and fields["autoRenew"]
    at = now()
    row = (await db.execute(update(Subscription).where(*plan_filter(owner), Subscription.c.id == identifier)
                            .values(updatedAt=at, **fields).returning(Subscription))).mappings().one()
    if any(row[key] != old[key] for key in ("amountMinor", "currency", "billingCycle")):
        await revision(db, row, at)
    await audit(db, row, "edited", "Subscription details updated", at)
    return row


async def remove_subscription(db: AsyncSession, owner: Owner, row: Record) -> None:
    at = now()
    removed = (await db.execute(update(Subscription).where(*plan_filter(owner), Subscription.c.id == row["id"])
                                .values(deletedAt=at, updatedAt=at, notes=None, websiteUrl=None)
                                .returning(Subscription))).mappings().one()
    await revision(db, removed, at)
    await audit(db, row, "deleted", "Subscription deleted", at)


def activity_view(row: Record) -> dict:
    metadata = row["metadata"] or {}
    savings = None
    if (metadata.get("simulated") is True and metadata.get("currency") in CURRENCIES
            and isinstance(metadata.get("annualMinor"), int)):
        savings = {"currency": metadata["currency"], "annual": metadata["annualMinor"] / 100}
    return {"id": row["id"], "subscriptionId": row["subscriptionId"], "provider": row["title"],
            "type": row["eventType"], "detail": row["description"], "at": iso(row["createdAt"]), "savings": savings}


async def list_activity(db: AsyncSession, owner: Owner, query: ActivityQuery, subscription: UUID | None = None) -> dict:
    where = [ActivityEvent.c.workspaceId == owner.id]
    if query.type:
        where.append(ActivityEvent.c.eventType == query.type)
    if subscription:
        where.append(ActivityEvent.c.subscriptionId == subscription)
    statement = (select(ActivityEvent).where(*where).order_by(ActivityEvent.c.createdAt.desc(), ActivityEvent.c.id.desc())
                 .offset((query.page - 1) * query.limit).limit(query.limit))
    rows = (await db.execute(statement)).mappings().all()
    total = (await db.execute(select(func.count()).select_from(ActivityEvent).where(*where))).scalar_one()
    return {"items": [activity_view(row) for row in rows], "total": total, "page": query.page, "limit": query.limit}


async def preferences(db: AsyncSession, owner: Owner) -> dict:
    statement = (
        select(UserSettings, User.c.displayName.label("accountName"), User.c.email)
        .join(Workspace, Workspace.c.id == UserSettings.c.workspaceId)
        .outerjoin(User, Workspace.c.userId == User.c.id)
        .where(Workspace.c.id == owner.id)
    )
    row = (await db.execute(statement)).mappings().one()
    return {
        "name": row["displayName"] or row["accountName"] or ("Alex Morgan" if owner.mode == "demo" else "Member"),
        "email": row["email"] or "", "currency": row["defaultCurrency"], "appearance": row["appearance"],
        "renewalAlerts": row["renewalAlerts"], "savingsAlerts": row["savingsAlerts"], "reminder": str(row["reminderDays"] or ""),
    }


async def update_preferences(db: AsyncSession, owner: Owner, patch: Preferences) -> dict:
    keys = {"name": "displayName", "currency": "defaultCurrency", "reminder": "reminderDays"}
    entries = patch.model_dump(exclude_unset=True)
    fields = {keys.get(name, name): (int(value) if value else None) if name == "reminder" else value
              for name, value in entries.items()}
    await db.execute(update(UserSettings).where(UserSettings.c.workspaceId == owner.id).values(updatedAt=now(), **fields))
    return await preferences(db, owner)


SAMPLE_PLANS = (
    ("Streamline", "Premium", "Entertainment", 1599, "monthly", "play", "violet", 2, 5),
    ("Soundwave", "Individual", "Entertainment", 1099, "monthly", "music", "mint", 5, 4),
    ("Cloudnest", "Plus · 200 GB", "Storage", 299, "monthly", "cloud", "sky", 8, 5),
    ("Studio North", "Creative Pro", "Productivity", 2400, "monthly", "pen", "rose", 13, 3),
    ("Form & Field", "All Access", "Lifestyle", 4200, "quarterly", "fitness", "amber", 18, 2),
    ("Workroom", "Personal Plus", "Productivity", 9600, "yearly", "layers", "indigo", 25, 1),
    ("Papertrail", "Reader", "Lifestyle", 699, "monthly", "book", "slate", 29, 0),
)


async def seed_workspace(db: AsyncSession, owner_id: UUID) -> None:
    current = now()
    rows = {}
    for name, plan, category, amount, cycle, icon, color, due, age in SAMPLE_PLANS:
        earlier = add_months(current.date(), -age)
        created = current.replace(year=earlier.year, month=earlier.month, day=earlier.day)
        row = (await db.execute(insert(Subscription).values(
            workspaceId=owner_id, providerName=name, planName=plan, category=category, amountMinor=amount,
            currency="GBP", billingCycle=cycle, icon=icon, color=color, reminderDays=3,
            nextBillingDate=current.date() + timedelta(days=due), createdAt=created, updatedAt=current,
        ).returning(Subscription))).mappings().one()
        rows[name] = row
        await revision(db, row, created)
    await audit(db, rows["Papertrail"], "added", "Subscription added", current)
    await audit(db, rows["Streamline"], "edited", "Subscription details updated", current - timedelta(days=2))
    await audit(db, rows["Workroom"], "added", "Subscription added", current - timedelta(days=5))


async def prune_expired(db: AsyncSession) -> None:
    current = now()
    await db.execute(delete(Workspace).where(Workspace.c.kind == "demo", Workspace.c.expiresAt <= current))
    await db.execute(delete(RateLimitBucket).where(RateLimitBucket.c.expiresAt <= current))
    await db.execute(delete(WebhookReceipt).where(WebhookReceipt.c.receivedAt < current - timedelta(days=30)))


async def start_demo(db: AsyncSession):
    await prune_expired(db)
    current = now()
    expires = current.replace(microsecond=current.microsecond // 1000 * 1000) + timedelta(seconds=DEMO_SECONDS)
    identifier = (await db.execute(insert(Workspace).values(kind="demo", expiresAt=expires).returning(Workspace.c.id))).scalar_one()
    await db.execute(insert(UserSettings).values(workspaceId=identifier, updatedAt=current))
    await seed_workspace(db, identifier)
    return identifier, expires


async def reset_demo(db: AsyncSession, owner: Owner) -> None:
    if owner.mode != "demo":
        raise ApiError(403, "demo_only", "Reset is available in Demo Mode.")
    await db.execute(delete(Subscription).where(Subscription.c.workspaceId == owner.id))
    await db.execute(delete(SubscriptionRevision).where(SubscriptionRevision.c.workspaceId == owner.id))
    await db.execute(delete(ActivityEvent).where(ActivityEvent.c.workspaceId == owner.id))
    await db.execute(delete(UserSettings).where(UserSettings.c.workspaceId == owner.id))
    await db.execute(insert(UserSettings).values(workspaceId=owner.id, updatedAt=now()))
    await seed_workspace(db, owner.id)

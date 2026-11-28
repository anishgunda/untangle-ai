from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .errors import ApiError, missing
from .models import AgentApproval, AgentEvent, CancellationConfirmation, CancellationTask, Subscription
from .records import Record, audit, get_subscription, plan_filter, revision
from .security import Owner, iso, now

TERMINAL = ("completed", "failed", "cancelled")
ADVANCING = ("starting", "running", "verifying")
DELAY = timedelta(milliseconds=1100)
APPROVAL_TYPE = "confirm_cancellation"
OFFER = "The demo provider offered 30% off the next bill. Continue to decline the offer and cancel this subscription."
Action = Literal["tick", "login", "approve", "reject", "pause", "resume", "exit"]


@dataclass(frozen=True)
class Step:
    status: str
    stage: str
    message: str
    paused_from: str | None = None


def transition(task: Record, action: Action) -> Step | None:
    status, stage, scenario = task["status"], task["stage"], task["scenario"]
    if status in TERMINAL:
        return None
    if action == "exit" or (action == "reject" and status == "waiting_for_approval"):
        return Step("cancelled", stage, "The demo task ended before cancellation.")
    if action == "pause" and status in ADVANCING:
        return Step("paused", stage, "Paused at your request.", status)
    if action == "resume" and status == "paused" and task["pausedFrom"] in ADVANCING:
        return Step(task["pausedFrom"], stage, "Resumed the demo task.")
    if action == "login" and status == "waiting_for_login":
        return Step("running", "membership", "Simulated sign-in completed. Opened membership settings.")
    if action == "approve" and status == "waiting_for_approval":
        return Step("verifying", "receipt", "You approved skipping the offer and submitting the cancellation. Checking the simulated receipt.")
    if action != "tick":
        return None
    if status == "starting":
        return (Step("waiting_for_login", "login", "The simulated provider requires sign-in.") if scenario == "login"
                else Step("running", "membership", "Found the subscription in membership settings."))
    if status == "running":
        if scenario == "error":
            return Step("failed", "error", "The simulated provider returned an error before submission.")
        if scenario == "confusing" and stage == "membership":
            return Step("running", "help", "The membership page redirected to Help. Found cancellation under billing support.")
        return Step("waiting_for_approval", "offer", "The provider showed a retention offer. Waiting for your decision.")
    if status == "verifying":
        return Step("completed", "receipt", "Verified the simulated confirmation that auto-renewal was turned off.")
    return None


@dataclass(frozen=True)
class AgentContext:
    db: AsyncSession
    owner: Owner


class CancellationAgentProvider(ABC):
    @abstractmethod
    async def start_task(self, context: AgentContext, subscription_id: UUID, scenario: str) -> dict: ...

    @abstractmethod
    async def get_task(self, context: AgentContext, identifier: UUID) -> dict: ...

    @abstractmethod
    async def get_events(self, context: AgentContext, identifier: UUID) -> list[dict]: ...

    @abstractmethod
    async def pause_task(self, context: AgentContext, identifier: UUID) -> dict: ...

    @abstractmethod
    async def resume_task(self, context: AgentContext, identifier: UUID) -> dict: ...

    @abstractmethod
    async def submit_approval(self, context: AgentContext, identifier: UUID, approval_id: UUID, approved: bool) -> dict: ...

    @abstractmethod
    async def cancel_task(self, context: AgentContext, identifier: UUID) -> dict: ...

    @abstractmethod
    async def simulate_login(self, context: AgentContext, identifier: UUID) -> dict: ...


def task_scope(context: AgentContext, identifier: UUID):
    return (CancellationTask.c.workspaceId == context.owner.id, CancellationTask.c.id == identifier)


async def owned_task(context: AgentContext, identifier: UUID) -> Record:
    stmt = (select(CancellationTask).outerjoin(Subscription, Subscription.c.id == CancellationTask.c.subscriptionId)
            .where(*task_scope(context, identifier), Subscription.c.deletedAt.is_(None),
                   (CancellationTask.c.subscriptionId.is_(None) | (Subscription.c.workspaceId == context.owner.id))))
    row = (await context.db.execute(stmt)).mappings().one_or_none()
    if row is None:
        raise missing("Task")
    return row


def approval_scope(context: AgentContext, task_id: UUID):
    return (AgentApproval.c.workspaceId == context.owner.id, AgentApproval.c.taskId == task_id,
            AgentApproval.c.actionType == APPROVAL_TYPE)


async def task_view(context: AgentContext, row: Record) -> dict:
    db, identifier = context.db, row["id"]
    event_query = (select(AgentEvent).join(CancellationTask, CancellationTask.c.id == AgentEvent.c.taskId)
                   .where(*task_scope(context, identifier)).order_by(AgentEvent.c.createdAt, AgentEvent.c.id))
    events = (await db.execute(event_query)).mappings().all()
    approval = None
    if row["status"] == "waiting_for_approval":
        pending = (await db.execute(select(AgentApproval).where(*approval_scope(context, identifier),
                                                                 AgentApproval.c.decision == "pending"))).mappings().one_or_none()
        if pending:
            approval = {"id": pending["id"], "title": "Approve cancellation", "message": pending["proposedAction"]}
    return {
        "id": identifier, "subscriptionId": row["subscriptionId"], "scenario": row["scenario"], "status": row["status"],
        "stage": row["stage"], "pausedFrom": row["pausedFrom"], "approval": approval,
        "events": [{"at": iso(event["createdAt"]), "message": event["message"], "status": event["status"]} for event in events],
    }


async def verify_receipt(context: AgentContext, prior: Record, item: Record, step: Step, at) -> None:
    db, owner = context.db, context.owner
    approved = (await db.execute(select(AgentApproval.c.id).where(
        *approval_scope(context, prior["id"]), AgentApproval.c.decision == "approved",
    ))).scalar_one_or_none()
    if not approved or step.stage != "receipt":
        raise ApiError(409, "verification_required", "The cancellation requires an approved simulated receipt.")
    if owner.mode == "demo":
        cancelled = (await db.execute(update(Subscription).where(*plan_filter(owner), Subscription.c.id == item["id"],
                                                                  Subscription.c.status == "active")
                                       .values(status="cancelled", autoRenew=False, cancelledAt=at, updatedAt=at)
                                       .returning(Subscription))).mappings().one_or_none()
        if cancelled is None:
            raise ApiError(409, "already_cancelled", "This subscription is already marked cancelled.")
        await revision(db, cancelled, at)
    await db.execute(insert(CancellationConfirmation).values(
        taskId=prior["id"], workspaceId=owner.id, subscriptionId=item["id"], verifiedAt=at,
        evidenceMetadata={"simulated": True, "method": "demo_receipt"},
    ))


async def advance(context: AgentContext, identifier: UUID, action: Action, approval_id: UUID | None = None) -> dict:
    db, owner = context.db, context.owner
    at = now()
    prior = await owned_task(context, identifier)
    if prior["mode"] != "demo":
        raise missing("Demo task")
    step = transition(prior, action)
    if action == "tick" and (step is None or prior["dueAt"] is None or prior["dueAt"] > at):
        return await task_view(context, prior)
    if step is None:
        if action == "exit" and prior["status"] in TERMINAL:
            return await task_view(context, prior)
        raise ApiError(409, "invalid_transition", "This action is no longer available for the current task state.")

    pending = update(AgentApproval).where(*approval_scope(context, identifier), AgentApproval.c.decision == "pending")
    if action in ("approve", "reject"):
        accepted = (await db.execute(pending.where(AgentApproval.c.id == approval_id)
                                     .values(decision="approved" if action == "approve" else "rejected", decidedAt=at)
                                     .returning(AgentApproval.c.id))).scalar_one_or_none()
        if not accepted:
            raise ApiError(409, "approval_unavailable", "This approval is no longer pending.")
    elif action == "exit":
        await db.execute(pending.values(decision="rejected", decidedAt=at))

    item = await get_subscription(db, owner, prior["subscriptionId"])
    if step.status == "completed":
        await verify_receipt(context, prior, item, step, at)
    if step.status == "waiting_for_approval":
        await db.execute(insert(AgentApproval).values(taskId=identifier, workspaceId=owner.id,
                                                      actionType=APPROVAL_TYPE, proposedAction=OFFER))
    task = (await db.execute(update(CancellationTask).where(*task_scope(context, identifier)).values(
        status=step.status, stage=step.stage, pausedFrom=step.paused_from, updatedAt=at,
        dueAt=at + DELAY if step.status in ADVANCING else None,
        completedAt=at if step.status in TERMINAL else None,
        errorMessage=step.message if step.status == "failed" else None,
    ).returning(CancellationTask))).mappings().one()
    await db.execute(insert(AgentEvent).values(taskId=identifier, eventType=action, status=step.status,
                                               message=step.message, createdAt=at))

    events = {
        "completed": ("completed", "Verified simulated cancellation"),
        "failed": ("failed", "Simulated cancellation failed"),
        "cancelled": ("exited", "Exited simulated cancellation"),
    }
    activity = (("approved", "Approved simulated cancellation") if action == "approve"
                else ("rejected", "Declined simulated cancellation") if action == "reject"
                else events.get(step.status))
    if activity:
        await audit(db, item, *activity, at)
    return await task_view(context, task)


class MockCancellationAgentProvider(CancellationAgentProvider):
    async def start_task(self, context: AgentContext, subscription_id: UUID, scenario: str) -> dict:
        db, owner = context.db, context.owner
        item = await get_subscription(db, owner, subscription_id)
        if item["status"] != "active":
            raise ApiError(409, "already_cancelled", "This subscription is already marked cancelled.")
        stmt = select(CancellationTask).where(CancellationTask.c.workspaceId == owner.id,
                                               CancellationTask.c.subscriptionId == subscription_id,
                                               CancellationTask.c.status.not_in(TERMINAL))
        existing = (await db.execute(stmt)).mappings().one_or_none()
        if existing:
            if existing["mode"] != "demo":
                raise ApiError(409, "live_task_active", "A live cancellation is already open for this subscription.")
            return await task_view(context, existing)
        at = now()
        row = (await db.execute(insert(CancellationTask).values(
            workspaceId=owner.id, subscriptionId=subscription_id, providerUrl=item["websiteUrl"], status="starting",
            scenario=scenario, stage="account", startedAt=at, updatedAt=at, dueAt=at + DELAY,
        ).returning(CancellationTask))).mappings().one()
        await db.execute(insert(AgentEvent).values(taskId=row["id"], eventType="start", status="starting",
                                                   message="Opened the simulated provider account.", createdAt=at))
        await audit(db, item, "attempt", "Started a simulated cancellation", at)
        return await task_view(context, row)

    async def get_task(self, context: AgentContext, identifier: UUID) -> dict:
        return await advance(context, identifier, "tick")

    async def get_events(self, context: AgentContext, identifier: UUID) -> list[dict]:
        return (await self.get_task(context, identifier))["events"]

    async def pause_task(self, context: AgentContext, identifier: UUID) -> dict:
        return await advance(context, identifier, "pause")

    async def resume_task(self, context: AgentContext, identifier: UUID) -> dict:
        return await advance(context, identifier, "resume")

    async def submit_approval(self, context: AgentContext, identifier: UUID, approval_id: UUID, approved: bool) -> dict:
        return await advance(context, identifier, "approve" if approved else "reject", approval_id)

    async def cancel_task(self, context: AgentContext, identifier: UUID) -> dict:
        return await advance(context, identifier, "exit")

    async def simulate_login(self, context: AgentContext, identifier: UUID) -> dict:
        return await advance(context, identifier, "login")


def get_provider() -> CancellationAgentProvider:
    return MockCancellationAgentProvider()


async def active_task(context: AgentContext, subscription_id: UUID) -> UUID | None:
    return (await context.db.execute(select(CancellationTask.c.id).where(
        CancellationTask.c.workspaceId == context.owner.id, CancellationTask.c.subscriptionId == subscription_id,
        CancellationTask.c.status.not_in(TERMINAL),
    ))).scalar_one_or_none()


async def reconcile(context: AgentContext, provider: CancellationAgentProvider) -> None:
    query = (
        select(CancellationTask.c.id).join(Subscription, Subscription.c.id == CancellationTask.c.subscriptionId)
        .where(CancellationTask.c.workspaceId == context.owner.id, CancellationTask.c.mode == "demo",
               CancellationTask.c.dueAt <= now(), *plan_filter(context.owner))
        .order_by(CancellationTask.c.dueAt).limit(20)
    )
    for identifier in (await context.db.execute(query)).scalars():
        await provider.get_task(context, identifier)


async def selected_tasks(context: AgentContext, provider: CancellationAgentProvider, subscription_id: UUID | None) -> list[dict]:
    if subscription_id is None:
        return []
    query = (
        select(CancellationTask.c.id).join(Subscription, Subscription.c.id == CancellationTask.c.subscriptionId)
        .where(CancellationTask.c.workspaceId == context.owner.id, CancellationTask.c.subscriptionId == subscription_id,
               CancellationTask.c.mode == "demo", *plan_filter(context.owner))
        .order_by(CancellationTask.c.createdAt.desc(), CancellationTask.c.id.desc()).limit(1)
    )
    identifier = (await context.db.execute(query)).scalar_one_or_none()
    return [await provider.get_task(context, identifier)] if identifier else []

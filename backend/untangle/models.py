from uuid import uuid4

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Column, Date, ForeignKeyConstraint, Index, Integer, MetaData, String, Table, text
from sqlalchemy.dialects.postgresql import ENUM, JSONB, TIMESTAMP, UUID

SCHEMA = "untangle"
metadata = MetaData(schema=SCHEMA)

WorkspaceKindType = ENUM("account", "demo", name="WorkspaceKind", schema=SCHEMA, create_type=False)
CurrencyType = ENUM("GBP", "USD", "EUR", name="Currency", schema=SCHEMA, create_type=False)
BillingCycleType = ENUM("weekly", "monthly", "quarterly", "yearly", name="BillingCycle", schema=SCHEMA, create_type=False)
CategoryType = ENUM("Entertainment", "Productivity", "Lifestyle", "Storage", "Other", name="Category", schema=SCHEMA, create_type=False)
SubscriptionStatusType = ENUM("active", "cancelled", name="SubscriptionStatus", schema=SCHEMA, create_type=False)
TaskStatusType = ENUM("created", "starting", "running", "waiting_for_login", "waiting_for_approval", "paused", "verifying", "completed", "failed", "cancelled", name="TaskStatus", schema=SCHEMA, create_type=False)
TaskModeType = ENUM("demo", "live", name="TaskMode", schema=SCHEMA, create_type=False)
ScenarioType = ENUM("standard", "login", "confusing", "error", name="Scenario", schema=SCHEMA, create_type=False)
BrowserStageType = ENUM("account", "login", "membership", "help", "offer", "receipt", "error", name="BrowserStage", schema=SCHEMA, create_type=False)
ApprovalDecisionType = ENUM("pending", "approved", "rejected", name="ApprovalDecision", schema=SCHEMA, create_type=False)
EventTypeType = ENUM("added", "edited", "deleted", "attempt", "approved", "rejected", "completed", "failed", "exited", name="EventType", schema=SCHEMA, create_type=False)
AppearanceType = ENUM("light", "dark", "system", name="Appearance", schema=SCHEMA, create_type=False)

User = Table(
    "User", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("clerkUserId", String(128), nullable=False),
    Column("displayName", String(120), nullable=False),
    Column("email", String(254)),
    Column("createdAt", TIMESTAMP(precision=3), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Column("updatedAt", TIMESTAMP(precision=3), nullable=False),
)

Workspace = Table(
    "Workspace", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("kind", WorkspaceKindType, nullable=False),
    Column("userId", UUID(as_uuid=True)),
    Column("expiresAt", TIMESTAMP(precision=3)),
    Column("createdAt", TIMESTAMP(precision=3), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    ForeignKeyConstraint(["userId"], ["untangle.User.id"], name="Workspace_userId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
)

Subscription = Table(
    "Subscription", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("workspaceId", UUID(as_uuid=True), nullable=False),
    Column("providerName", String(80), nullable=False),
    Column("planName", String(80), nullable=False),
    Column("websiteUrl", String(300)),
    Column("category", CategoryType, nullable=False),
    Column("amountMinor", Integer, nullable=False),
    Column("currency", CurrencyType, nullable=False),
    Column("billingCycle", BillingCycleType, nullable=False),
    Column("nextBillingDate", Date, nullable=False),
    Column("reminderDays", Integer),
    Column("autoRenew", Boolean, nullable=False, server_default=text("true")),
    Column("notes", String(1500)),
    Column("icon", String(16), nullable=False),
    Column("color", String(16), nullable=False),
    Column("status", SubscriptionStatusType, nullable=False, server_default=text("'active'")),
    Column("cancelledAt", TIMESTAMP(precision=3)),
    Column("deletedAt", TIMESTAMP(precision=3)),
    Column("createdAt", TIMESTAMP(precision=3), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Column("updatedAt", TIMESTAMP(precision=3), nullable=False),
    ForeignKeyConstraint(["workspaceId"], ["untangle.Workspace.id"], name="Subscription_workspaceId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
)

SubscriptionRevision = Table(
    "SubscriptionRevision", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("workspaceId", UUID(as_uuid=True), nullable=False),
    Column("subscriptionId", UUID(as_uuid=True), nullable=False),
    Column("status", SubscriptionStatusType),
    Column("amountMinor", Integer, nullable=False),
    Column("currency", CurrencyType, nullable=False),
    Column("billingCycle", BillingCycleType, nullable=False),
    Column("recordedAt", TIMESTAMP(precision=3), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    ForeignKeyConstraint(["workspaceId"], ["untangle.Workspace.id"], name="SubscriptionRevision_workspaceId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
    ForeignKeyConstraint(["workspaceId","subscriptionId"], ["untangle.Subscription.workspaceId","untangle.Subscription.id"], name="SubscriptionRevision_workspaceId_subscriptionId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
)

ActivityEvent = Table(
    "ActivityEvent", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("workspaceId", UUID(as_uuid=True), nullable=False),
    Column("subscriptionId", UUID(as_uuid=True)),
    Column("eventType", EventTypeType, nullable=False),
    Column("title", String(80), nullable=False),
    Column("description", String(240), nullable=False),
    Column("metadata", JSONB),
    Column("createdAt", TIMESTAMP(precision=3), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    ForeignKeyConstraint(["workspaceId"], ["untangle.Workspace.id"], name="ActivityEvent_workspaceId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
    ForeignKeyConstraint(["workspaceId","subscriptionId"], ["untangle.Subscription.workspaceId","untangle.Subscription.id"], name="ActivityEvent_workspaceId_subscriptionId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
)

UserSettings = Table(
    "UserSettings", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("workspaceId", UUID(as_uuid=True), nullable=False),
    Column("displayName", String(60)),
    Column("defaultCurrency", CurrencyType, nullable=False, server_default=text("'GBP'")),
    Column("renewalAlerts", Boolean, nullable=False, server_default=text("true")),
    Column("savingsAlerts", Boolean, nullable=False, server_default=text("true")),
    Column("reminderDays", Integer),
    Column("appearance", AppearanceType, nullable=False, server_default=text("'light'")),
    Column("createdAt", TIMESTAMP(precision=3), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Column("updatedAt", TIMESTAMP(precision=3), nullable=False),
    ForeignKeyConstraint(["workspaceId"], ["untangle.Workspace.id"], name="UserSettings_workspaceId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
)

CancellationTask = Table(
    "CancellationTask", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("workspaceId", UUID(as_uuid=True), nullable=False),
    Column("subscriptionId", UUID(as_uuid=True)),
    Column("providerUrl", String(300)),
    Column("status", TaskStatusType, nullable=False),
    Column("mode", TaskModeType, nullable=False, server_default=text("'demo'")),
    Column("scenario", ScenarioType, nullable=False),
    Column("stage", BrowserStageType, nullable=False),
    Column("pausedFrom", TaskStatusType),
    Column("dueAt", TIMESTAMP(precision=3)),
    Column("externalAgentSessionId", String(128)),
    Column("startedAt", TIMESTAMP(precision=3), nullable=False),
    Column("completedAt", TIMESTAMP(precision=3)),
    Column("errorMessage", String(240)),
    Column("createdAt", TIMESTAMP(precision=3), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Column("updatedAt", TIMESTAMP(precision=3), nullable=False),
    ForeignKeyConstraint(["workspaceId"], ["untangle.Workspace.id"], name="CancellationTask_workspaceId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
    ForeignKeyConstraint(["workspaceId","subscriptionId"], ["untangle.Subscription.workspaceId","untangle.Subscription.id"], name="CancellationTask_workspaceId_subscriptionId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
)

AgentEvent = Table(
    "AgentEvent", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("taskId", UUID(as_uuid=True), nullable=False),
    Column("eventType", String(24), nullable=False),
    Column("status", TaskStatusType, nullable=False),
    Column("message", String(240), nullable=False),
    Column("safeMetadata", JSONB),
    Column("createdAt", TIMESTAMP(precision=3), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    ForeignKeyConstraint(["taskId"], ["untangle.CancellationTask.id"], name="AgentEvent_taskId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
)

AgentApproval = Table(
    "AgentApproval", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("taskId", UUID(as_uuid=True), nullable=False),
    Column("workspaceId", UUID(as_uuid=True), nullable=False),
    Column("actionType", String(40), nullable=False),
    Column("proposedAction", String(240), nullable=False),
    Column("decision", ApprovalDecisionType, nullable=False, server_default=text("'pending'")),
    Column("decidedAt", TIMESTAMP(precision=3)),
    ForeignKeyConstraint(["workspaceId","taskId"], ["untangle.CancellationTask.workspaceId","untangle.CancellationTask.id"], name="AgentApproval_workspaceId_taskId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
)

ProviderCancellationRoute = Table(
    "ProviderCancellationRoute", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("provider_domain", String(253), nullable=False, unique=True),
    Column("route_url", String(300), nullable=False),
    Column("verification_status", String(16), nullable=False),
    Column("success_count", Integer, nullable=False),
    Column("failure_count", Integer, nullable=False),
    Column("last_verified_at", TIMESTAMP(timezone=True), nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("updated_at", TIMESTAMP(timezone=True), nullable=False),
    CheckConstraint("verification_status IN ('verified', 'stale')", name="ProviderCancellationRoute_status_valid"),
)

BrowserCandidate = Table(
    "BrowserCandidate", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("workspaceId", UUID(as_uuid=True), nullable=False),
    Column("provider", String(80), nullable=False),
    Column("url", String(300), nullable=False),
    Column("receiptDetails", String(600)),
    ForeignKeyConstraint(["workspaceId"], ["untangle.Workspace.id"], ondelete="CASCADE"),
)
Index("BrowserCandidate_owner_provider_url", BrowserCandidate.c.workspaceId, BrowserCandidate.c.provider,
      BrowserCandidate.c.url, unique=True)

LiveBrowserRun = Table(
    "LiveBrowserRun", metadata,
    Column("taskId", UUID(as_uuid=True), primary_key=True),
    Column("workspaceId", UUID(as_uuid=True), nullable=False),
    Column("subscriptionId", UUID(as_uuid=True)),
    Column("candidateId", UUID(as_uuid=True)),
    Column("capability", String(64), nullable=False),
    Column("expiresAt", TIMESTAMP(precision=3), nullable=False),
    Column("sessionId", String(80)),
    Column("browserMode", String(16), nullable=False, server_default=text("'extension'")),
    Column("browserSessionId", String(80)),
    Column("browserTargetId", String(80)),
    Column("pageContext", JSONB),
    Column("discovery", JSONB),
    Column("pending", JSONB),
    Column("answered", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("outcome", String(24)),
    ForeignKeyConstraint(["workspaceId", "taskId", "subscriptionId"],
                         ["untangle.CancellationTask.workspaceId", "untangle.CancellationTask.id", "untangle.CancellationTask.subscriptionId"],
                         name="LiveBrowserRun_task_fkey", ondelete="CASCADE"),
)


CancellationConfirmation = Table(
    "CancellationConfirmation", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, default=uuid4),
    Column("taskId", UUID(as_uuid=True), nullable=False),
    Column("workspaceId", UUID(as_uuid=True), nullable=False),
    Column("subscriptionId", UUID(as_uuid=True)),
    Column("confirmationReference", String(128)),
    Column("evidenceMetadata", JSONB, nullable=False),
    Column("verifiedAt", TIMESTAMP(precision=3), nullable=False),
    ForeignKeyConstraint(["workspaceId","taskId","subscriptionId"], ["untangle.CancellationTask.workspaceId","untangle.CancellationTask.id","untangle.CancellationTask.subscriptionId"], name="CancellationConfirmation_workspaceId_taskId_subscriptionId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
    ForeignKeyConstraint(["workspaceId","subscriptionId"], ["untangle.Subscription.workspaceId","untangle.Subscription.id"], name="CancellationConfirmation_workspaceId_subscriptionId_fkey", ondelete="CASCADE", onupdate="CASCADE"),
)

ClerkIdentityEvent = Table(
    "ClerkIdentityEvent", metadata,
    Column("clerkUserId", String(128), primary_key=True),
    Column("lastEventAt", TIMESTAMP(precision=3), nullable=False),
    Column("deletedAt", TIMESTAMP(precision=3)),
)

WebhookReceipt = Table(
    "WebhookReceipt", metadata,
    Column("id", String(128), primary_key=True),
    Column("receivedAt", TIMESTAMP(precision=3), nullable=False, server_default=text("CURRENT_TIMESTAMP")),
)

RateLimitBucket = Table(
    "RateLimitBucket", metadata,
    Column("key", String(160), primary_key=True),
    Column("count", Integer, nullable=False),
    Column("expiresAt", TIMESTAMP(precision=3), nullable=False),
)

Index("User_clerkUserId_key", User.c.clerkUserId, unique=True)
Index("Workspace_userId_key", Workspace.c.userId, unique=True)
Index("Workspace_kind_expiresAt_idx", Workspace.c.kind, Workspace.c.expiresAt)
Index("Subscription_workspaceId_status_deletedAt_idx", Subscription.c.workspaceId, Subscription.c.status, Subscription.c.deletedAt)
Index("Subscription_workspaceId_nextBillingDate_idx", Subscription.c.workspaceId, Subscription.c.nextBillingDate)
Index("Subscription_nextBillingDate_idx", Subscription.c.nextBillingDate)
Index("Subscription_workspaceId_id_key", Subscription.c.workspaceId, Subscription.c.id, unique=True)
Index("SubscriptionRevision_workspaceId_recordedAt_idx", SubscriptionRevision.c.workspaceId, SubscriptionRevision.c.recordedAt)
Index("SubscriptionRevision_workspaceId_subscriptionId_recordedAt_idx", SubscriptionRevision.c.workspaceId, SubscriptionRevision.c.subscriptionId, SubscriptionRevision.c.recordedAt)
Index("ActivityEvent_workspaceId_createdAt_idx", ActivityEvent.c.workspaceId, ActivityEvent.c.createdAt)
Index("ActivityEvent_workspaceId_subscriptionId_createdAt_idx", ActivityEvent.c.workspaceId, ActivityEvent.c.subscriptionId, ActivityEvent.c.createdAt)
Index("UserSettings_workspaceId_key", UserSettings.c.workspaceId, unique=True)
Index("CancellationTask_workspaceId_subscriptionId_createdAt_idx", CancellationTask.c.workspaceId, CancellationTask.c.subscriptionId, CancellationTask.c.createdAt)
Index("CancellationTask_workspaceId_dueAt_idx", CancellationTask.c.workspaceId, CancellationTask.c.dueAt)
Index("CancellationTask_workspaceId_id_key", CancellationTask.c.workspaceId, CancellationTask.c.id, unique=True)
Index("CancellationTask_workspaceId_id_subscriptionId_key", CancellationTask.c.workspaceId, CancellationTask.c.id, CancellationTask.c.subscriptionId, unique=True)
Index("AgentEvent_taskId_createdAt_id_idx", AgentEvent.c.taskId, AgentEvent.c.createdAt, AgentEvent.c.id)
Index("AgentApproval_taskId_actionType_key", AgentApproval.c.taskId, AgentApproval.c.actionType, unique=True)
Index("CancellationConfirmation_taskId_key", CancellationConfirmation.c.taskId, unique=True)
Index("CancellationConfirmation_workspaceId_verifiedAt_idx", CancellationConfirmation.c.workspaceId, CancellationConfirmation.c.verifiedAt)
Index("CancellationConfirmation_workspaceId_taskId_subscriptionId_key", CancellationConfirmation.c.workspaceId, CancellationConfirmation.c.taskId, CancellationConfirmation.c.subscriptionId, unique=True)
Index("WebhookReceipt_receivedAt_idx", WebhookReceipt.c.receivedAt)
Index("RateLimitBucket_expiresAt_idx", RateLimitBucket.c.expiresAt)

Workspace.append_constraint(CheckConstraint(
    '"kind" = \'account\' AND "userId" IS NOT NULL AND "expiresAt" IS NULL OR '
    '"kind" = \'demo\' AND "userId" IS NULL AND "expiresAt" IS NOT NULL',
    name="Workspace_kind_requires_correct_owner",
))
Subscription.append_constraint(CheckConstraint('"amountMinor" BETWEEN 1 AND 100000000', name="Subscription_amount_bounds"))
Subscription.append_constraint(CheckConstraint(
    '("status" = \'cancelled\' AND "cancelledAt" IS NOT NULL AND NOT "autoRenew") OR '
    '("status" = \'active\' AND "cancelledAt" IS NULL)',
    name="Subscription_status_consistent",
))
for table in (Subscription, UserSettings):
    table.append_constraint(CheckConstraint('"reminderDays" IS NULL OR "reminderDays" IN (1, 3, 7, 14)',
                                            name=f"{table.name}_supported_reminder"))
AgentApproval.append_constraint(CheckConstraint(
    '("decision" = \'pending\') = ("decidedAt" IS NULL)', name="AgentApproval_decision_consistent",
))
Index("CancellationTask_one_in_progress_per_subscription", CancellationTask.c.workspaceId, CancellationTask.c.subscriptionId,
      unique=True, postgresql_where=CancellationTask.c.status.not_in(("completed", "failed", "cancelled")))

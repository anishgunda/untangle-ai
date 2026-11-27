-- CreateSchema
CREATE SCHEMA IF NOT EXISTS "untangle";

-- CreateEnum
CREATE TYPE "untangle"."WorkspaceKind" AS ENUM ('account', 'demo');

-- CreateEnum
CREATE TYPE "untangle"."Currency" AS ENUM ('GBP', 'USD', 'EUR');

-- CreateEnum
CREATE TYPE "untangle"."BillingCycle" AS ENUM ('weekly', 'monthly', 'quarterly', 'yearly');

-- CreateEnum
CREATE TYPE "untangle"."Category" AS ENUM ('Entertainment', 'Productivity', 'Lifestyle', 'Storage', 'Other');

-- CreateEnum
CREATE TYPE "untangle"."SubscriptionStatus" AS ENUM ('active', 'cancelled');

-- CreateEnum
CREATE TYPE "untangle"."TaskStatus" AS ENUM ('created', 'starting', 'running', 'waiting_for_login', 'waiting_for_approval', 'paused', 'verifying', 'completed', 'failed', 'cancelled');

-- CreateEnum
CREATE TYPE "untangle"."TaskMode" AS ENUM ('demo');

-- CreateEnum
CREATE TYPE "untangle"."Scenario" AS ENUM ('standard', 'login', 'confusing', 'error');

-- CreateEnum
CREATE TYPE "untangle"."BrowserStage" AS ENUM ('account', 'login', 'membership', 'help', 'offer', 'receipt', 'error');

-- CreateEnum
CREATE TYPE "untangle"."ApprovalDecision" AS ENUM ('pending', 'approved', 'rejected');

-- CreateEnum
CREATE TYPE "untangle"."EventType" AS ENUM ('added', 'edited', 'deleted', 'attempt', 'approved', 'rejected', 'completed', 'failed', 'exited');

-- CreateEnum
CREATE TYPE "untangle"."Appearance" AS ENUM ('light', 'dark', 'system');

-- CreateTable
CREATE TABLE "untangle"."User" (
    "id" UUID NOT NULL,
    "clerkUserId" VARCHAR(128) NOT NULL,
    "displayName" VARCHAR(120) NOT NULL,
    "email" VARCHAR(254),
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "User_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."Workspace" (
    "id" UUID NOT NULL,
    "kind" "untangle"."WorkspaceKind" NOT NULL,
    "userId" UUID,
    "expiresAt" TIMESTAMP(3),
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "Workspace_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."Subscription" (
    "id" UUID NOT NULL,
    "workspaceId" UUID NOT NULL,
    "providerName" VARCHAR(80) NOT NULL,
    "planName" VARCHAR(80) NOT NULL,
    "websiteUrl" VARCHAR(300),
    "category" "untangle"."Category" NOT NULL,
    "amountMinor" INTEGER NOT NULL,
    "currency" "untangle"."Currency" NOT NULL,
    "billingCycle" "untangle"."BillingCycle" NOT NULL,
    "nextBillingDate" DATE NOT NULL,
    "reminderDays" INTEGER,
    "autoRenew" BOOLEAN NOT NULL DEFAULT true,
    "notes" VARCHAR(1500),
    "icon" VARCHAR(16) NOT NULL,
    "color" VARCHAR(16) NOT NULL,
    "status" "untangle"."SubscriptionStatus" NOT NULL DEFAULT 'active',
    "cancelledAt" TIMESTAMP(3),
    "deletedAt" TIMESTAMP(3),
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "Subscription_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."SubscriptionRevision" (
    "id" BIGSERIAL NOT NULL,
    "workspaceId" UUID NOT NULL,
    "subscriptionId" UUID NOT NULL,
    "status" "untangle"."SubscriptionStatus",
    "amountMinor" INTEGER NOT NULL,
    "currency" "untangle"."Currency" NOT NULL,
    "billingCycle" "untangle"."BillingCycle" NOT NULL,
    "recordedAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "SubscriptionRevision_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."ActivityEvent" (
    "id" UUID NOT NULL,
    "workspaceId" UUID NOT NULL,
    "subscriptionId" UUID,
    "eventType" "untangle"."EventType" NOT NULL,
    "title" VARCHAR(80) NOT NULL,
    "description" VARCHAR(240) NOT NULL,
    "metadata" JSONB,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "ActivityEvent_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."UserSettings" (
    "id" UUID NOT NULL,
    "workspaceId" UUID NOT NULL,
    "displayName" VARCHAR(60),
    "defaultCurrency" "untangle"."Currency" NOT NULL DEFAULT 'GBP',
    "renewalAlerts" BOOLEAN NOT NULL DEFAULT true,
    "savingsAlerts" BOOLEAN NOT NULL DEFAULT true,
    "reminderDays" INTEGER,
    "appearance" "untangle"."Appearance" NOT NULL DEFAULT 'light',
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "UserSettings_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."CancellationTask" (
    "id" UUID NOT NULL,
    "workspaceId" UUID NOT NULL,
    "subscriptionId" UUID NOT NULL,
    "providerUrl" VARCHAR(300),
    "status" "untangle"."TaskStatus" NOT NULL,
    "mode" "untangle"."TaskMode" NOT NULL DEFAULT 'demo',
    "scenario" "untangle"."Scenario" NOT NULL,
    "stage" "untangle"."BrowserStage" NOT NULL,
    "pausedFrom" "untangle"."TaskStatus",
    "dueAt" TIMESTAMP(3),
    "externalAgentSessionId" VARCHAR(128),
    "startedAt" TIMESTAMP(3) NOT NULL,
    "completedAt" TIMESTAMP(3),
    "errorMessage" VARCHAR(240),
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "CancellationTask_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."AgentEvent" (
    "id" BIGSERIAL NOT NULL,
    "taskId" UUID NOT NULL,
    "eventType" VARCHAR(24) NOT NULL,
    "status" "untangle"."TaskStatus" NOT NULL,
    "message" VARCHAR(240) NOT NULL,
    "safeMetadata" JSONB,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "AgentEvent_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."AgentApproval" (
    "id" UUID NOT NULL,
    "taskId" UUID NOT NULL,
    "workspaceId" UUID NOT NULL,
    "actionType" VARCHAR(40) NOT NULL,
    "proposedAction" VARCHAR(240) NOT NULL,
    "decision" "untangle"."ApprovalDecision" NOT NULL DEFAULT 'pending',
    "decidedAt" TIMESTAMP(3),

    CONSTRAINT "AgentApproval_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."CancellationConfirmation" (
    "id" UUID NOT NULL,
    "taskId" UUID NOT NULL,
    "workspaceId" UUID NOT NULL,
    "subscriptionId" UUID NOT NULL,
    "confirmationReference" VARCHAR(128),
    "evidenceMetadata" JSONB NOT NULL,
    "verifiedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "CancellationConfirmation_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."ClerkIdentityEvent" (
    "clerkUserId" VARCHAR(128) NOT NULL,
    "lastEventAt" TIMESTAMP(3) NOT NULL,
    "deletedAt" TIMESTAMP(3),

    CONSTRAINT "ClerkIdentityEvent_pkey" PRIMARY KEY ("clerkUserId")
);

-- CreateTable
CREATE TABLE "untangle"."WebhookReceipt" (
    "id" VARCHAR(128) NOT NULL,
    "receivedAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "WebhookReceipt_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "untangle"."RateLimitBucket" (
    "key" VARCHAR(160) NOT NULL,
    "count" INTEGER NOT NULL,
    "expiresAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "RateLimitBucket_pkey" PRIMARY KEY ("key")
);

-- CreateIndex
CREATE UNIQUE INDEX "User_clerkUserId_key" ON "untangle"."User"("clerkUserId");

-- CreateIndex
CREATE UNIQUE INDEX "Workspace_userId_key" ON "untangle"."Workspace"("userId");

-- CreateIndex
CREATE INDEX "Workspace_kind_expiresAt_idx" ON "untangle"."Workspace"("kind", "expiresAt");

-- CreateIndex
CREATE INDEX "Subscription_workspaceId_status_deletedAt_idx" ON "untangle"."Subscription"("workspaceId", "status", "deletedAt");

-- CreateIndex
CREATE INDEX "Subscription_workspaceId_nextBillingDate_idx" ON "untangle"."Subscription"("workspaceId", "nextBillingDate");

-- CreateIndex
CREATE INDEX "Subscription_nextBillingDate_idx" ON "untangle"."Subscription"("nextBillingDate");

-- CreateIndex
CREATE UNIQUE INDEX "Subscription_workspaceId_id_key" ON "untangle"."Subscription"("workspaceId", "id");

-- CreateIndex
CREATE INDEX "SubscriptionRevision_workspaceId_recordedAt_idx" ON "untangle"."SubscriptionRevision"("workspaceId", "recordedAt");

-- CreateIndex
CREATE INDEX "SubscriptionRevision_workspaceId_subscriptionId_recordedAt_idx" ON "untangle"."SubscriptionRevision"("workspaceId", "subscriptionId", "recordedAt");

-- CreateIndex
CREATE INDEX "ActivityEvent_workspaceId_createdAt_idx" ON "untangle"."ActivityEvent"("workspaceId", "createdAt");

-- CreateIndex
CREATE INDEX "ActivityEvent_workspaceId_subscriptionId_createdAt_idx" ON "untangle"."ActivityEvent"("workspaceId", "subscriptionId", "createdAt");

-- CreateIndex
CREATE UNIQUE INDEX "UserSettings_workspaceId_key" ON "untangle"."UserSettings"("workspaceId");

-- CreateIndex
CREATE INDEX "CancellationTask_workspaceId_subscriptionId_createdAt_idx" ON "untangle"."CancellationTask"("workspaceId", "subscriptionId", "createdAt");

-- CreateIndex
CREATE INDEX "CancellationTask_workspaceId_dueAt_idx" ON "untangle"."CancellationTask"("workspaceId", "dueAt");

-- CreateIndex
CREATE UNIQUE INDEX "CancellationTask_workspaceId_id_key" ON "untangle"."CancellationTask"("workspaceId", "id");

-- CreateIndex
CREATE UNIQUE INDEX "CancellationTask_workspaceId_id_subscriptionId_key" ON "untangle"."CancellationTask"("workspaceId", "id", "subscriptionId");

-- CreateIndex
CREATE INDEX "AgentEvent_taskId_createdAt_id_idx" ON "untangle"."AgentEvent"("taskId", "createdAt", "id");

-- CreateIndex
CREATE UNIQUE INDEX "AgentApproval_taskId_actionType_key" ON "untangle"."AgentApproval"("taskId", "actionType");

-- CreateIndex
CREATE UNIQUE INDEX "CancellationConfirmation_taskId_key" ON "untangle"."CancellationConfirmation"("taskId");

-- CreateIndex
CREATE INDEX "CancellationConfirmation_workspaceId_verifiedAt_idx" ON "untangle"."CancellationConfirmation"("workspaceId", "verifiedAt");

-- CreateIndex
CREATE UNIQUE INDEX "CancellationConfirmation_workspaceId_taskId_subscriptionId_key" ON "untangle"."CancellationConfirmation"("workspaceId", "taskId", "subscriptionId");

-- CreateIndex
CREATE INDEX "WebhookReceipt_receivedAt_idx" ON "untangle"."WebhookReceipt"("receivedAt");

-- CreateIndex
CREATE INDEX "RateLimitBucket_expiresAt_idx" ON "untangle"."RateLimitBucket"("expiresAt");

-- AddForeignKey
ALTER TABLE "untangle"."Workspace" ADD CONSTRAINT "Workspace_userId_fkey" FOREIGN KEY ("userId") REFERENCES "untangle"."User"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."Subscription" ADD CONSTRAINT "Subscription_workspaceId_fkey" FOREIGN KEY ("workspaceId") REFERENCES "untangle"."Workspace"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."SubscriptionRevision" ADD CONSTRAINT "SubscriptionRevision_workspaceId_fkey" FOREIGN KEY ("workspaceId") REFERENCES "untangle"."Workspace"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."SubscriptionRevision" ADD CONSTRAINT "SubscriptionRevision_workspaceId_subscriptionId_fkey" FOREIGN KEY ("workspaceId", "subscriptionId") REFERENCES "untangle"."Subscription"("workspaceId", "id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."ActivityEvent" ADD CONSTRAINT "ActivityEvent_workspaceId_fkey" FOREIGN KEY ("workspaceId") REFERENCES "untangle"."Workspace"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."ActivityEvent" ADD CONSTRAINT "ActivityEvent_workspaceId_subscriptionId_fkey" FOREIGN KEY ("workspaceId", "subscriptionId") REFERENCES "untangle"."Subscription"("workspaceId", "id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."UserSettings" ADD CONSTRAINT "UserSettings_workspaceId_fkey" FOREIGN KEY ("workspaceId") REFERENCES "untangle"."Workspace"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."CancellationTask" ADD CONSTRAINT "CancellationTask_workspaceId_fkey" FOREIGN KEY ("workspaceId") REFERENCES "untangle"."Workspace"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."CancellationTask" ADD CONSTRAINT "CancellationTask_workspaceId_subscriptionId_fkey" FOREIGN KEY ("workspaceId", "subscriptionId") REFERENCES "untangle"."Subscription"("workspaceId", "id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."AgentEvent" ADD CONSTRAINT "AgentEvent_taskId_fkey" FOREIGN KEY ("taskId") REFERENCES "untangle"."CancellationTask"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."AgentApproval" ADD CONSTRAINT "AgentApproval_workspaceId_taskId_fkey" FOREIGN KEY ("workspaceId", "taskId") REFERENCES "untangle"."CancellationTask"("workspaceId", "id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."CancellationConfirmation" ADD CONSTRAINT "CancellationConfirmation_workspaceId_taskId_subscriptionId_fkey" FOREIGN KEY ("workspaceId", "taskId", "subscriptionId") REFERENCES "untangle"."CancellationTask"("workspaceId", "id", "subscriptionId") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "untangle"."CancellationConfirmation" ADD CONSTRAINT "CancellationConfirmation_workspaceId_subscriptionId_fkey" FOREIGN KEY ("workspaceId", "subscriptionId") REFERENCES "untangle"."Subscription"("workspaceId", "id") ON DELETE CASCADE ON UPDATE CASCADE;

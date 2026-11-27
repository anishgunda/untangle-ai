REVOKE ALL ON SCHEMA "untangle" FROM PUBLIC;

ALTER TABLE "untangle"."Workspace" ADD CONSTRAINT "Workspace_kind_requires_correct_owner"
  CHECK (("kind" = 'account' AND "userId" IS NOT NULL AND "expiresAt" IS NULL)
      OR ("kind" = 'demo' AND "userId" IS NULL AND "expiresAt" IS NOT NULL));

ALTER TABLE "untangle"."Subscription" ADD CONSTRAINT "Subscription_amount_bounds"
  CHECK ("amountMinor" BETWEEN 1 AND 100000000);
ALTER TABLE "untangle"."Subscription" ADD CONSTRAINT "Subscription_status_consistent"
  CHECK (("status" = 'cancelled' AND "cancelledAt" IS NOT NULL AND NOT "autoRenew")
      OR ("status" = 'active' AND "cancelledAt" IS NULL));
ALTER TABLE "untangle"."Subscription" ADD CONSTRAINT "Subscription_supported_reminder"
  CHECK ("reminderDays" IS NULL OR "reminderDays" IN (1, 3, 7, 14));
ALTER TABLE "untangle"."UserSettings" ADD CONSTRAINT "UserSettings_supported_reminder"
  CHECK ("reminderDays" IS NULL OR "reminderDays" IN (1, 3, 7, 14));
ALTER TABLE "untangle"."AgentApproval" ADD CONSTRAINT "AgentApproval_decision_consistent"
  CHECK (("decision" = 'pending') = ("decidedAt" IS NULL));
CREATE UNIQUE INDEX "CancellationTask_one_in_progress_per_subscription"
  ON "untangle"."CancellationTask" ("workspaceId", "subscriptionId")
  WHERE "status" NOT IN ('completed', 'failed', 'cancelled');

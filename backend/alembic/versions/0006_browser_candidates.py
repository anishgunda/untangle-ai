"""Allow browser tasks before a subscription's price and renewal are known."""
from alembic import op
from sqlalchemy import inspect

from untangle.models import BrowserCandidate

revision = "0006_browser_candidates"
down_revision = "0005_provider_routes"
branch_labels = depends_on = None


def upgrade():
    BrowserCandidate.create(op.get_bind(), checkfirst=True)
    inspector = inspect(op.get_bind())
    for table in ("CancellationTask", "LiveBrowserRun", "CancellationConfirmation"):
        op.execute(f'ALTER TABLE untangle."{table}" ALTER COLUMN "subscriptionId" DROP NOT NULL')
    op.execute('ALTER TABLE untangle."LiveBrowserRun" ADD COLUMN IF NOT EXISTS "candidateId" uuid')
    for name in ("LiveBrowserRun", "CancellationConfirmation"):
        key = name + "_owned_task"
        if key not in {f["name"] for f in inspector.get_foreign_keys(name, schema="untangle")}:
            op.create_foreign_key(key, name, "CancellationTask", ["workspaceId", "taskId"], ["workspaceId", "id"],
                                  source_schema="untangle", referent_schema="untangle", ondelete="CASCADE")


def downgrade():
    raise RuntimeError("Preserve customer browser tasks by restoring a pre-migration backup.")

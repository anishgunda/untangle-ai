from alembic import op

revision = "0007_candidate_receipt"
down_revision = "0006_browser_candidates"
branch_labels = depends_on = None


def upgrade():
    op.execute('ALTER TABLE untangle."BrowserCandidate" ADD COLUMN IF NOT EXISTS "receiptDetails" varchar(600)')


def downgrade():
    raise RuntimeError("Preserve customer-confirmed receipt details by restoring a backup.")

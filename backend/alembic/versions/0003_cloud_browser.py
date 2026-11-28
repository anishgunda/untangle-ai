from alembic import op

revision = "0003_cloud_browser"
down_revision = "0002_live_browser"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE untangle."LiveBrowserRun"
        ADD COLUMN IF NOT EXISTS "browserMode" varchar(16) NOT NULL DEFAULT 'extension',
        ADD COLUMN IF NOT EXISTS "browserSessionId" varchar(80),
        ADD COLUMN IF NOT EXISTS "browserTargetId" varchar(80)""")


def downgrade():
    raise RuntimeError("Cloud browser task state is retained for active sessions.")

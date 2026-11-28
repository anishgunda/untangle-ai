from alembic import op

revision = "0004_browser_observations"
down_revision = "0003_cloud_browser"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE untangle."LiveBrowserRun"
        ADD COLUMN IF NOT EXISTS "pageContext" jsonb,
        ADD COLUMN IF NOT EXISTS "discovery" jsonb""")


def downgrade():
    raise RuntimeError("Browser discovery evidence is retained for active tasks.")

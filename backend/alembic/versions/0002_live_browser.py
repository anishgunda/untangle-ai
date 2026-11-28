from alembic import op

from untangle.models import LiveBrowserRun

revision = "0002_live_browser"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TYPE untangle."TaskMode" ADD VALUE IF NOT EXISTS 'live'""")
    LiveBrowserRun.create(op.get_bind())


def downgrade():
    raise RuntimeError("Live tasks may contain cancellation evidence. Restore a database backup to roll back.")

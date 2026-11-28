from alembic import op

from untangle.models import ProviderCancellationRoute

revision = "0005_provider_routes"
down_revision = "0004_browser_observations"
branch_labels = None
depends_on = None


def upgrade():
    ProviderCancellationRoute.create(op.get_bind(), checkfirst=True)


def downgrade():
    ProviderCancellationRoute.drop(op.get_bind(), checkfirst=True)

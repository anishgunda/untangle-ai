from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006_monthly_budget"
down_revision = "0005_provider_routes"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("UserSettings", sa.Column("monthlyBudget", JSONB), schema="untangle")


def downgrade():
    op.drop_column("UserSettings", "monthlyBudget", schema="untangle")

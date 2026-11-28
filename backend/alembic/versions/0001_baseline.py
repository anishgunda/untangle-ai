from pathlib import Path

from alembic import op
from sqlalchemy import inspect, text

from untangle.models import SCHEMA, metadata

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def execute_ddl(filename: str) -> None:
    # These baseline assets contain only single-statement DDL.
    contents = (Path(__file__).parent / filename).read_text(encoding="utf-8")
    for statement in contents.split(";"):
        if statement.strip():
            op.execute(text(statement))


def upgrade() -> None:
    inspector = inspect(op.get_bind())
    tables = [table for table in metadata.tables.values() if table.name not in {"LiveBrowserRun", "ProviderCancellationRoute"}]
    expected = {table.name: {column.name for column in table.columns} for table in tables}
    expected["UserSettings"].discard("monthlyBudget")
    existing = set(inspector.get_table_names(schema=SCHEMA))
    if not existing.intersection(expected):
        execute_ddl("0001_initial.sql")
        execute_ddl("0001_guardrails.sql")
        return
    for table, columns in expected.items():
        if table not in existing:
            raise RuntimeError(f"Existing Untangle schema is incomplete: missing {table}.")
        actual = {column["name"] for column in inspector.get_columns(table, schema=SCHEMA)}
        if not columns <= actual:
            raise RuntimeError(f"Existing Untangle schema is incompatible: missing columns in {table}.")
    checks = {
        "Workspace": {"Workspace_kind_requires_correct_owner"},
        "Subscription": {"Subscription_amount_bounds", "Subscription_status_consistent", "Subscription_supported_reminder"},
        "UserSettings": {"UserSettings_supported_reminder"},
        "AgentApproval": {"AgentApproval_decision_consistent"},
    }
    for table, names in checks.items():
        actual = {check["name"] for check in inspector.get_check_constraints(table, schema=SCHEMA)}
        if not names <= actual:
            raise RuntimeError(f"Existing Untangle schema is missing constraints on {table}.")
    for table in tables:
        expected_keys = {key.name for key in table.foreign_key_constraints}
        actual_keys = {key["name"] for key in inspector.get_foreign_keys(table.name, schema=SCHEMA)}
        if not expected_keys <= actual_keys:
            raise RuntimeError(f"Existing Untangle schema is missing foreign keys on {table.name}.")
        expected_indexes = {index.name for index in table.indexes}
        actual_indexes = {index["name"] for index in inspector.get_indexes(table.name, schema=SCHEMA)}
        if not expected_indexes <= actual_indexes:
            raise RuntimeError(f"Existing Untangle schema is missing indexes on {table.name}.")
    task_indexes = {index["name"] for index in inspector.get_indexes("CancellationTask", schema=SCHEMA)}
    if "CancellationTask_one_in_progress_per_subscription" not in task_indexes:
        raise RuntimeError("Existing Untangle schema is missing the active task constraint.")


def downgrade() -> None:
    raise RuntimeError("The baseline may contain adopted account data. Restore from a database backup to roll it back.")

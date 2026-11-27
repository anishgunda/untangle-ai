import asyncio
import sys

from alembic import context
from sqlalchemy import text

from untangle.config import settings
from untangle.db import database_engine
from untangle.models import metadata

url = settings().direct_database_url or settings().database_url
if not url:
    raise RuntimeError("Set DIRECT_DATABASE_URL or DATABASE_URL for Alembic.")
if context.is_offline_mode():
    raise RuntimeError("The baseline requires a live connection to check existing databases.")


def include_name(name, kind, parents):
    if kind == "schema":
        return name == "untangle"
    if kind == "table":
        return parents.get("schema_name") == "untangle"
    return True


def run(connection):
    connection.execute(text('CREATE SCHEMA IF NOT EXISTS "untangle"'))
    connection.commit()
    context.configure(connection=connection, target_metadata=metadata, include_schemas=True,
                      version_table_schema="untangle", include_name=include_name)
    with context.begin_transaction():
        context.run_migrations()


async def migrate():
    engine = database_engine(url, pool_size=1)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run)
    finally:
        await engine.dispose()


if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

asyncio.run(migrate())

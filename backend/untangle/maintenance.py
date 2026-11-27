import argparse
import asyncio
import sys

from .db import sessions
from .records import prune_expired, seed_workspace
from .models import UserSettings, Workspace
from .security import DEMO_SECONDS, now

from datetime import timedelta
from sqlalchemy import insert


async def run(seed: bool):
    factory = sessions()
    try:
        async with factory.begin() as tx:
            await prune_expired(tx)
            if seed:
                current = now()
                workspace = (await tx.execute(insert(Workspace).values(
                    kind="demo", expiresAt=current + timedelta(seconds=DEMO_SECONDS),
                ).returning(Workspace.c.id))).scalar_one()
                await tx.execute(insert(UserSettings).values(workspaceId=workspace, updatedAt=current))
                await seed_workspace(tx, workspace)
            print("Temporary demo fixture seeded." if seed else "Expired demo data pruned.")
    finally:
        await factory.kw["bind"].dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed-demo", action="store_true")
    args = parser.parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run(args.seed_demo))

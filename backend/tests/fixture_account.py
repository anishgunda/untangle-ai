"""Start a loopback test API with the real JWT verifier and a disposable fixture identity."""
import asyncio
import os
import secrets
import sys
import time
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit

import jwt
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from dotenv import load_dotenv


async def main():
    db = os.environ["TEST_DATABASE_URL"]
    if urlsplit(db).hostname not in {"127.0.0.1", "localhost"} or "test" not in db and "journey" not in db:
        raise SystemExit("Use a separate loopback test database.")
    load_dotenv(".env.local")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer = "https://fixture.invalid"
    origin = "http://localhost:3000"
    os.environ.update(DATABASE_URL=db, CLERK_ISSUER=issuer, APP_ORIGINS=origin, CLERK_AUTHORIZED_PARTIES=origin,
                      CLERK_JWT_KEY=key.public_key().public_bytes(serialization.Encoding.PEM,
                        serialization.PublicFormat.SubjectPublicKeyInfo).decode(), LIVE_BROWSER_LOCAL_FIXTURE="true",
                      DEMO_COOKIE_SECURE="false", DEMO_SESSION_SECRET=secrets.token_hex(48),
                      BROWSERBASE_API_KEY="", BROWSERBASE_PROJECT_ID="")
    from untangle.main import app
    from untangle.db import sessions
    from untangle.security import ensure_account
    subject = "user_fixture_" + uuid4().hex
    async with sessions().begin() as tx:
        await ensure_account(tx, subject, "Fixture Customer", None, False)
    issued = int(time.time())
    token = jwt.encode({"iss":issuer,"sub":subject,"sid":"sess_fixture","azp":origin,
                        "iat":issued,"nbf":issued-1,"exp":issued+1200}, key, algorithm="RS256")
    directory = Path(".runtime")
    directory.mkdir(exist_ok=True)
    (directory / "fixture-session").write_text(token)
    try:
        await uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=8019,access_log=False)).serve()
    finally:
        (directory / "fixture-session").unlink(missing_ok=True)


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())

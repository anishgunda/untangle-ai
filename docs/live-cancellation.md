# Extension-first billing and cancellation

## Run the app in VS Code

Use the repository root as the working directory. Install Node 22.12+ or 24, Python 3.12+, and Docker Desktop or PostgreSQL. Start from the repository’s existing local environment configuration. On a fresh checkout, copy `.env.example` to `.env` and fill in the database, Clerk and H settings. The frontend reads Next.js environment files. The backend reads the root `.env` or process environment variables.

In a PowerShell terminal, install the dependencies, build the unpacked extension and migrate the **development database**.

```powershell
docker compose up -d postgres
npm ci
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements-dev.txt
npm run extension:build
Push-Location backend
..\.venv\Scripts\python -m alembic upgrade head
..\.venv\Scripts\python -m untangle
```

In another terminal at the root, run `npm run dev`. Visit [the dashboard](http://localhost:3000/dashboard) and sign in. In development, enable Developer mode in Chrome at `chrome://extensions` and load `extension/dist` once. The unpacked build has a stable public ID. A customer with the deployed extension can start directly from the dashboard.

## Configuration

| Component | Settings |
| --- | --- |
| Next.js | `FASTAPI_URL`, `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY`. Set `NEXT_PUBLIC_UNTANGLE_EXTENSION_ID` to the published Chrome extension ID and `NEXT_PUBLIC_UNTANGLE_EXTENSION_INSTALL_URL` to its listing before building. |
| Extension | Set `UNTANGLE_APP_ORIGINS` to the stable staging web origin and `UNTANGLE_EXTENSION_API_URL` to the matching staging Render service origin before running `npm run extension:build`. The extension connects directly to FastAPI for its authenticated task WebSocket. |
| FastAPI and Clerk | `DATABASE_URL`, optional `DIRECT_DATABASE_URL` for migrations, `CLERK_ISSUER`, `CLERK_SECRET_KEY`, `APP_ORIGINS`, `CLERK_AUTHORIZED_PARTIES`. Both origin lists must include the staging frontend when running there. See the root README for demo and webhook settings. |
| H Agents | `HAI_API_KEY`; optional `HAI_API_BASE_URL` and `HAI_MODEL`. The API starts a server-side agent, supplies observations and receives tool requests. |
| Hosted fallback | Optional `BROWSERBASE_API_KEY` and `BROWSERBASE_PROJECT_ID`. The user selects **Continue without installing** when the hosted browser is available. Existing tasks retain their browser mode. |
| Local fixture | `LIVE_BROWSER_LOCAL_FIXTURE=true` on the local backend allows the controlled provider at `http://127.0.0.1:4173`. Leave this off in hosted environments. |
| AWS receipts | Install `python -m pip install -r backend/requirements-receipts.txt`. Set `TEXTRACT_REGION` and grant the backend AWS identity `textract:AnalyzeExpense`. Boto3 supports an IAM role or `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and an optional `AWS_SESSION_TOKEN`. |
| Cognee | Optional `COGNEE_API_KEY` and `COGNEE_DATASET` (default `public-billing-routes`). Add [the public source notes](public-billing-routes.txt) to that dataset in Cognee and run its cognify operation. Queries contain catalog service and biller names only. |

## Customer flow

From a tracked subscription choose **Cancel with Untangle**, or use **Cancel a subscription** on the dashboard. Choose the actual biller. If the service is unknown, provide the official billing URL. A candidate can exist without a known price or renewal date. Approve Chrome’s site permission when prompted. On Chrome 155 or later, Untangle opens the provider beside the workspace in Split View when Chrome allows the pair. **Open provider tab** is available for separate tabs. H follows safe billing controls and highlights the final review action. Login, MFA and the final confirmation happen on the provider page. Local confirmation starts verification automatically when recognizable receipt wording appears.

For a budget, choose **Lower my monthly spend**, enter the target, and describe services or features to keep. Check the protected services before inspecting. Each account has its own progress row. Proposals use annualized minor units within one currency and display monthly equivalents. A temporary offer’s recurring projection uses its post-offer rate. Missing prices, other currencies and a remaining target gap are shown separately. The customer can deselect changes. **Review selected changes** checks the latest price and terms before advancing through provider tabs one at a time. A provider receipt supports the confirmed forecast.

A Google Play purchase belongs in the purchasing Google account’s subscriptions portal, including when the service itself has another management page. **Find a billing partner with Cognee** retrieves a candidate portal and asks the customer to confirm the biller on their receipt. Untangle checks a returned destination against the known public portal and checks the service identity on the account page. Direct verified management routes use PostgreSQL. [Google Play subscription management](https://support.google.com/googleplay/answer/7018481)

Receipt import accepts one PNG, JPEG or single-page PDF of up to 4 MiB. AWS processes the uploaded bytes. The customer can correct the extracted merchant, price, currency and line items. Untangle keeps the corrected candidate details. The provider page establishes the current account state. [Textract AnalyzeExpense](https://docs.aws.amazon.com/textract/latest/APIReference/API_AnalyzeExpense.html)

## 90-second presentation outline

Start the local fixture in a third terminal with `.\.venv\Scripts\python extension/fixture/server.py`. Use a fresh demo Chrome profile with the extension installed. The fixture starts signed in with its provider tabs closed. Use the signed-in Untangle dashboard for this demonstration. **Try Interactive Demo** opens the separate guest simulation.

| Presentation time | What to show |
| --- | --- |
| 0–20 s | Choose **Lower my monthly spend**, set GBP 60, type “Keep my music and cloud backups”, then choose **Use four controlled fixture accounts** and **Check my options**. |
| 20–45 s | Show the task-owned provider tab. The fixture publishes current prices and plan terms. H can navigate the video retention screen and discover the Basic design tier and lost team sharing. |
| 45–65 s | Review the monthly projection when discovery finishes. Toggle a change to show how the total and target gap respond. |
| 65–90 s | Choose **Review selected changes**. Make each final click in its provider tab. Show the resulting receipts and confirmed forecast as they arrive. |

These are presentation cues. Live H and provider response times determine actual elapsed time. To replay, clear site data for the loopback fixture in the disposable demo profile. This affects that profile’s fixture accounts only.

## Verification commands for later

```powershell
npm run typecheck
npm run lint
npm test
npm run extension:build
npm run extension:test
.\.venv\Scripts\python -m pytest backend/tests
npm run test:e2e
```

Use a separate, migrated PostgreSQL database for `TEST_DATABASE_URL`. Set `CHROMIUM_TEST_EXECUTABLE` for the Python Chromium checks or a custom Chrome for Testing executable. The extension smoke test uses ports 3000 and 4173 in its own browser profile. Stop the development servers on those ports before running it.

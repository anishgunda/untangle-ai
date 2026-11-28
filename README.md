# Untangle AI

**[Open the live app](https://untangle-ai-three.vercel.app)** · [API health](https://untangle-ai-api.onrender.com/api/v1/health)

Untangle AI brings your subscriptions, spending and upcoming renewals into one dashboard. When you want to cancel, an H Company agent navigates the provider’s website in Chrome. You can watch it work, review the provider’s terms and make the final click yourself.

## Try it

1. Open the live app and sign in with Clerk. Your private workspace starts empty. Use **Try Interactive Demo** to explore with sample data and simulated cancellations.
2. Choose **Add subscription** and enter the provider, price, billing cycle and next billing date. Add the provider’s HTTPS website or billing URL if you want to try live cancellation.
3. Use the dashboard to see monthly spend and upcoming renewals. Open a subscription to review its billing details and activity.
4. Choose **Cancel with Untangle** on a subscription to open the live cancellation workspace. Install the Chrome extension first using the instructions below.
5. Return to the dashboard and use **Monthly budget** to compare ways to reduce your spending.

## Live cancellation in Chrome

The cancellation workspace puts **agent progress on the left** and the **live provider tab on the right** when Chrome Split View is available. You see the provider page as the agent opens menus and follows eligible links. If Split View is unavailable, open the provider tab directly or use the view-only mirror.

- **Start.** The extension opens the provider site in your Chrome profile. It can use an existing provider login when the site recognizes that session.
- **Watch or take over.** The agent navigates toward billing and cancellation. If the provider asks for sign-in or a security check, complete it in the provider tab and choose **Check and continue**. Untangle checks the current page before resuming.
- **Confirm.** Review the terms on the provider site and make the final cancellation click yourself. Then choose **I confirmed on the provider site** so Untangle can look for confirmation.
- **Verify.** Untangle updates the subscription or renewal forecast when the provider shows explicit confirmation. Unclear results stay unverified. Use **Back to subscription** to end the task and return to billing details.

### Install the extension locally

From the repository root, run `npm ci` and `npm run extension:build`. Open `chrome://extensions`, enable **Developer mode**, and choose **Load unpacked**. Select the repository’s `extension` folder. The extension supports Chrome 116+, and automatic native Split View requires Chrome 155+.

In Untangle, open a subscription and select **Cancel with Untangle**. Paste the extension ID if prompted. Approve the provider’s Chrome permission request, then select **Start cancellation** again. [Extension setup and browser controls](docs/live-cancellation.md)

## How H Company is used

**Live navigation.** FastAPI creates an H Company Agents API v2 session with custom tools for observing the page, selecting controls, navigating, requesting help and checking the provider’s confirmation. The paired extension runs allowed actions in the assigned Chrome tab. The browser retains the provider login, and H receives selected page observations. In the H dashboard, open the run to see calls such as `observe_page`, `click_element` and `lookup_cancellation_route`.

**Verified route cache.** `lookup_cancellation_route` checks PostgreSQL for a reusable public cancellation URL on the current provider domain. A first visit can return `miss`. When Untangle observes recognized cancellation controls on an eligible public route, it can save that route for later sessions. The cache contains only eligible public URLs. Chrome checks that a cached route still leads to cancellation controls and returns to ordinary navigation if it fails.

**Budget recommendations.** Untangle shows how far your tracked monthly spending is above your target. If there’s a gap, it sends H the eligible subscriptions, their costs and the services you want to keep. H suggests up to three distinct options and explains the tradeoffs. For overlapping services such as ChatGPT and Claude, separate options might keep one and suggest dropping the other. Untangle calculates projected savings from the saved prices and billing cycles. If H is unavailable, Untangle offers cost-based options. Start cancellations separately from the subscription page.

Both features use the H model configured via `HAI_MODEL`. If it is unset, H chooses its platform default. [H Company Agents API](https://hcompany.ai/agents-api)

## Stack

| Layer | Technology |
| --- | --- |
| Web app | Next.js and TypeScript on Vercel |
| Authentication | Clerk |
| API | FastAPI and Pydantic on Render |
| Database | PostgreSQL on Supabase, SQLAlchemy and Alembic |
| Agent and browser | H Company Agents API v2 and a Manifest V3 Chrome extension |

FastAPI verifies the signed-in session and scopes subscription, task and budget data to the account workspace. Guest demos use separate seeded workspaces. The Chrome extension pairs with a cancellation task using a short-lived ticket over WebSocket. Prices are stored in integer minor units and dashboard totals are shown in the selected currency.

## Run locally

Use Node.js 22.12+ or 24.x, Python 3.12+ and PostgreSQL. Copy `.env.example` to `.env` and configure `POSTGRES_PASSWORD`, `DATABASE_URL`, and a random `DEMO_SESSION_SECRET` of at least 32 characters. Keep `DEMO_COOKIE_SECURE=false` for local HTTP.

```sh
docker compose up -d postgres
npm ci
python -m venv .venv
# Activate .venv for your shell before running the following commands.
python -m pip install -r backend/requirements-dev.txt
python -m alembic -c backend/alembic.ini upgrade head
```

Run `python -m untangle` from `backend` and `npm run dev` from the repository root in a second terminal.

- Open the [local app](http://localhost:3000) or [FastAPI docs](http://127.0.0.1:8000/api/v1/docs).
- For sign-in, configure the Clerk publishable and secret keys, `CLERK_ISSUER`, and the allowed app origins from `.env.example`.
- For H features, set `HAI_API_KEY` and `HAI_API_BASE_URL` on FastAPI. Keep API keys server-side. Point Vercel’s `FASTAPI_URL` at Render in production.
- Use the runtime PostgreSQL connection for `DATABASE_URL` and a direct or session-mode connection for `DIRECT_DATABASE_URL` when applying migrations. [Supabase connection modes](https://supabase.com/docs/guides/database/connecting-to-postgres)

## Verify changes

Run `npm run typecheck`, `npm test`, and `npm run build` from the root. For backend integration tests, set `TEST_DATABASE_URL` to a migrated test database and run `python -m pytest` from `backend`. Run `npm run extension:build` and `npm run extension:test` to check Chrome behavior with local fixtures. Use `npm run test:e2e` for dashboard flows after installing Playwright Chromium.

| Location | Contents |
| --- | --- |
| [src/features](src/features) | Dashboard, subscription, budget and cancellation UI |
| [backend/untangle](backend/untangle) | FastAPI routes, H agent integration and browser controls |
| [backend/alembic](backend/alembic) | Database migrations |
| [extension](extension) | Chrome extension and browser fixtures |
| [docs](docs) | Setup and deployment guides |

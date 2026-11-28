# Untangle AI

Untangle AI helps people track recurring subscriptions, understand what they cost, and cancel them with guidance from an H Company agent.

[Open Untangle](https://untangle-ai-three.vercel.app) · [Backend health](https://untangle-ai-api.onrender.com/api/v1/health) · [Live cancellation guide](docs/live-cancellation.md)

## What’s built

| Area | Features |
| --- | --- |
| Accounts | Public landing page, Clerk sign-up and sign-in, protected dashboard, and private account data. |
| Subscriptions | Add, edit, delete, search and filter subscriptions. View provider details, pricing, billing dates, and renewal settings. |
| Dashboard and savings | Recurring spending by currency and category, spending history, upcoming renewals, potential savings, and projected charges avoided after verified cancellations. |
| Activity and settings | Subscription and cancellation history, display and currency preferences, and renewal reminder settings. |
| Interactive demo | Seeded guest workspaces with separate data. Guests can manage sample subscriptions, try simulated cancellations, reset the demo, and exit. |
| Live cancellation | Signed-in users can watch the provider’s site in Untangle, take over to sign in, and resume the agent. The agent guides navigation and the user makes the final cancellation click. |

## How live cancellation works

1. **Start a task.** Untangle opens the provider’s saved HTTPS billing URL in a fresh Browserbase session and shows the live browser next to the agent activity.
2. **Guide the browser.** FastAPI starts an H Company Agents API session. H requests tools to read visible page evidence, scroll, highlight controls and navigate permitted links, menus and tabs. FastAPI checks each action against the latest observation. The workspace shows observed account details and retention terms separately from the saved subscription.
3. **Hand over when needed.** The user signs in or completes a security check in the provider tab. **Check and continue** checks the current page before resuming H.
4. **Confirm and verify.** The user makes the final cancellation click. Untangle updates the subscription and savings forecast only when the provider shows a recognizable confirmation. It records unfamiliar outcomes as unverified.

The Chrome prototype adds a view-only mirror beside agent activity. Sign-in, security checks and the final click use the native provider tab. Existing Browserbase tasks retain their original browser mode. [Browser setup and controls](docs/live-cancellation.md)

## Monthly budget and batch cancellation

In the dashboard, save a monthly target and list services you want to keep. H suggests cancellations and Untangle calculates the projected savings from the tracked billing cycles. Review the selection before starting. Batch cancellation uses extension 0.4.0 or later and requires Chrome provider access. Keep an Untangle workspace tab open in the paired browser while the queue runs.

Up to three H sessions run at a time across the app. Set `HAI_CONCURRENCY` lower if your account has fewer slots. **Preview agent** opens the existing cancellation workspace and attaches its provider tab to Split View when Chrome supports it. The customer approves and performs the final action for each provider.

Use **Import recurring charges** for a CSV with Date, Merchant or Description, Amount, and optionally Currency. Untangle reads the file in the browser. Review and save each draft individually.

## Stack and deployment

| Layer | Technology |
| --- | --- |
| Web app | Next.js, TypeScript, Tailwind and shadcn/ui on Vercel |
| Identity | Clerk |
| API | FastAPI and Pydantic on Render |
| Database | PostgreSQL on Supabase, with SQLAlchemy and Alembic |
| Agent and browser | H Company Agents API for decisions and a paired Chrome extension for provider navigation |

## Local setup

Use Node.js 22.12+ in the 22.x series or Node.js 24.x, Python 3.12+, and PostgreSQL.

1. Copy `.env.example` to `.env`. Set `POSTGRES_PASSWORD` for Docker Compose and `DATABASE_URL` for FastAPI. The Compose URL has the form `postgresql://untangle:<encoded-password>@127.0.0.1:5432/untangle`. Use an existing PostgreSQL server by setting its URL in place of the Compose URL.
2. Set a high-entropy `DEMO_SESSION_SECRET` of at least 32 characters in `.env`. The local HTTP settings use `DEMO_COOKIE_SECURE=false`.
3. Install dependencies and apply the database migration. Activate the Python environment in each terminal that runs Python.

```sh
docker compose up -d postgres
npm ci
python -m venv .venv
# Activate .venv for your shell.
python -m pip install -r backend/requirements-dev.txt
python -m alembic -c backend/alembic.ini upgrade head
```

From the `backend` directory, run `python -m untangle`. In a second terminal at the repository root, run `npm run dev`. The launcher uses a compatible asyncio loop on Windows.

- Open [Untangle AI](http://localhost:3000). Use **Sign in**, **Sign up**, or **Try the demo** to enter the workspace. The interactive demo works once PostgreSQL and the demo signing secret are configured.
- Open [FastAPI API documentation](http://127.0.0.1:8000/api/v1/docs) or [the readiness check](http://127.0.0.1:8000/api/v1/health).

## Clerk and hosting

Create a Clerk application and enable email locally. Enable Google in that application to offer Google sign-in. Set its publishable and secret keys, and set `CLERK_ISSUER` to the exact Clerk Frontend API URL, including `https://`. FastAPI verifies RS256 session tokens against the issuer's HTTPS JWKS or the optional pinned `CLERK_JWT_KEY`. It validates expiration, not-before, issue time, user and session claims, authorized party when present, and audience when `CLERK_AUDIENCE` is configured. Use `CLERK_AUTHORIZED_PARTIES` and `APP_ORIGINS` to list the exact application origins. [Clerk manual JWT verification](https://clerk.com/docs/guides/sessions/manual-jwt-verification)

Register `POST /api/v1/webhooks/clerk` in Clerk and subscribe to `user.created`, `user.updated` and `user.deleted`. Set that endpoint's `CLERK_WEBHOOK_SIGNING_SECRET`. The API provisions the local account from Clerk on the first authenticated request if the webhook is still pending. [Clerk webhook setup](https://clerk.com/docs/guides/development/webhooks/syncing)

For hosting, run FastAPI on an HTTPS-capable Python host. Set `FASTAPI_URL` in Next.js before building the frontend. The Next.js rewrite keeps browser traffic same-origin and forwards the Clerk session or demo cookie to FastAPI. Use environment settings on the appropriate hosts, enable `DEMO_COOKIE_SECURE=true`, and configure the launcher to trust only the ingress proxies you control.

For Render, link the source repository and use the root `render.yaml` Blueprint. It defines a free FastAPI web service, applies Alembic migrations before starting, and checks database readiness at `/api/v1/health`. Enter the database URLs in Render. After the API is healthy, set Vercel's `FASTAPI_URL` to the Render service origin and rebuild the frontend. To enable real accounts, add `CLERK_ISSUER` and `CLERK_SECRET_KEY` in Render and the Clerk publishable and secret keys in Vercel. Add `CLERK_WEBHOOK_SIGNING_SECRET` in Render when registering the webhook. [Render Blueprint reference](https://render.com/docs/blueprint-spec)

Supabase can supply PostgreSQL. Use a pooled runtime URL for `DATABASE_URL` and a direct or session-mode URL for `DIRECT_DATABASE_URL` when running Alembic. The migration role needs access to the private `untangle` schema. Keep this schema out of Supabase's Data API exposed schemas. [Supabase database connection modes](https://supabase.com/docs/guides/database/connecting-to-postgres)

Configure `HAI_API_KEY` and `HAI_API_BASE_URL` on FastAPI. Keep `BROWSERBASE_API_KEY` and `BROWSERBASE_PROJECT_ID` for existing remote-browser tasks. Keep the API keys server-side. The health endpoint reports H and Browserbase connectivity and the active browser mode. [Live cancellation configuration](docs/live-cancellation.md)

## Data and authorization

- A `User` maps one Clerk identity to an account workspace. New accounts start empty. Demo visitors each get an independently seeded workspace and an eight-hour signed, HttpOnly cookie. Reset reseeds that workspace. Exit deletes it. Expired namespaces are rejected and are cleaned up at demo creation or by running `python -m untangle.maintenance` from `backend`. Use `--seed-demo` for a temporary database fixture.
- `Subscription` uses integer minor units for prices. `SubscriptionRevision` supplies recorded spending history. `ActivityEvent` and `UserSettings` hold audit events and preferences. Each financial total is scoped to one currency. Savings distinguish potential savings, simulated avoided charges, and forecasts based on verified provider confirmations.
- `CancellationTask`, `AgentEvent`, `AgentApproval` and `CancellationConfirmation` record both cancellation paths. `LiveBrowserRun` tracks the task grant, H and browser sessions, and pending tool calls.
- FastAPI derives the owner from the verified Clerk session or demo cookie. API bodies reject extra fields. The API applies request size limits, strict origin checks, signed webhook validation, and database-backed throttling on sensitive actions.

### Migrating an existing database

The Alembic baseline creates the private schema on an empty database. For an existing compatible Untangle Prisma schema, it checks the application tables, columns, indexes and ownership constraints, then records the Alembic revision without recreating data. Run `alembic upgrade head` on the intended database once before serving traffic. Stop application writes while switching backends. Keep a database backup for rollback.

## API

The API uses `{ data }` for successful JSON responses and `{ error: { code, message } }` for application errors. All paths below are relative to `/api/v1`.

| Routes | Purpose |
| --- | --- |
| `GET /health`, `GET /docs`, `GET /openapi.json` | Database readiness, integration status, and API documentation. |
| `GET /profile`, `GET /workspace` | Caller profile and dashboard bundle. The bundle accepts `subscription=<id>` for task and activity details. |
| `GET, POST /subscriptions` | List and create owned subscriptions. List supports search, filtering, sorting and pagination. |
| `GET, PATCH, DELETE /subscriptions/:id` | Read, edit or remove an owned subscription. |
| `GET /dashboard/{summary,spending,upcoming-renewals}` | Currency totals, recorded spending and due dates. |
| `GET /activity`, `GET /savings`, `GET, PATCH /settings` | Paginated audit events, savings estimates and preferences. |
| `POST /tasks/cancel`, `GET /tasks/:id`, `GET /tasks/:id/events` | Start and read a simulation. |
| `POST /tasks/:id/{pause,resume,approve,reject,login,exit}` | Control the simulation. Approval and rejection require `approvalId`. |
| `POST /live-cancellations`, `GET /live-cancellations/subscriptions/:id` | Start or recover an authenticated live cancellation. |
| `GET /live-cancellations/:id/preview`, `POST /live-cancellations/:id/{poll,result,control}` | Serve the authorized preview and coordinate browser actions, sign-in checks, and user controls. |
| `POST, DELETE /demo/session`, `POST /demo/session/exit`, `POST /demo/reset` | Open, exit and reset anonymous demos. |
| `POST /webhooks/clerk` | Process signed identity lifecycle events. |

## Verification

Run `npm run typecheck`, `npm run lint`, `npm test`, and `npm run build` from the repository root. For Python integration tests, migrate a dedicated PostgreSQL test database and export `TEST_DATABASE_URL` in the shell. Run `python -m pytest` from `backend`. Those tests use local RSA-signed Clerk-shaped tokens and signed webhook fixtures.

Run `npx playwright install chromium` and `npm run test:e2e` from the root with the Python environment active. Playwright launches the local FastAPI and Next.js servers. Set `PLAYWRIGHT_API_EXTERNAL=1` to use an already-running API. Set `PLAYWRIGHT_USE_BUILD=1` to test an existing production build. The optional hosted Clerk browser test uses Clerk development keys and `CLERK_TEST_USER_EMAIL`.

The live deployment has been checked for connectivity to H and Browserbase. Backend integration tests and a local Chromium fixture covered the sign-in check, return to billing, safe navigation, and the manual final-click safeguard. A signed-in Grammarly cancellation remains unverified end to end.

## Repository map

| Path | Contents |
| --- | --- |
| [src/features](src/features) | Dashboard, subscriptions, savings, activity, settings, and cancellation UI |
| [src/services](src/services) | Frontend API clients |
| [backend/untangle](backend/untangle) | FastAPI routes, account access, analytics, agent prompts, and browser tools |
| [backend/alembic](backend/alembic) | Database migrations |
| [extension](extension) | Chrome extension and browser fixtures |
| [docs](docs) | Integration, deployment, and Chrome Web Store guides |

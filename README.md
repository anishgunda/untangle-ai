# Untangle AI

Untangle AI tracks subscriptions, recurring spending, renewals and savings. The Next.js dashboard uses Clerk for sessions and calls a FastAPI backend backed by PostgreSQL. The original cancellation workspace uses a simulated provider and browser preview.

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

## Data and authorization

- A `User` maps one Clerk identity to an account workspace. New accounts start empty. Demo visitors each get an independently seeded workspace and an eight-hour signed, HttpOnly cookie. Reset reseeds that workspace. Exit deletes it. Expired namespaces are rejected and are cleaned up at demo creation or by running `python -m untangle.maintenance` from `backend`. Use `--seed-demo` for a temporary database fixture.
- `Subscription` uses integer minor units for prices. `SubscriptionRevision` supplies recorded spending history. `ActivityEvent` and `UserSettings` hold audit events and preferences. Each financial total is scoped to one currency. Savings distinguish potential savings, simulated avoided charges, and confirmed real savings.
- `CancellationTask`, `AgentEvent`, `AgentApproval` and `CancellationConfirmation` record both cancellation paths. `LiveBrowserRun` tracks the task grant, H session and pending tool call. The live path records a verified result after the user confirms on the provider site.
- FastAPI derives the owner from the verified Clerk session or demo cookie. API bodies reject extra fields. The API applies request size limits, strict origin checks, signed webhook validation, and database-backed throttling on sensitive actions.

### Migrating an existing database

The Alembic baseline creates the private schema on an empty database. For an existing compatible Untangle Prisma schema, it checks the application tables, columns, indexes and ownership constraints, then records the Alembic revision without recreating data. Run `alembic upgrade head` on the intended database once before serving traffic. Stop application writes while switching backends. Keep a database backup for rollback.

## API

The API uses `{ data }` for successful JSON responses and `{ error: { code, message } }` for application errors. All paths below are relative to `/api/v1`.

| Routes | Purpose |
| --- | --- |
| `GET /health`, `GET /docs`, `GET /openapi.json` | Database readiness and OpenAPI. |
| `GET /profile`, `GET /workspace` | Caller profile and dashboard bundle. The bundle accepts `subscription=<id>` for task and activity details. |
| `GET, POST /subscriptions` | List and create owned subscriptions. List supports search, filtering, sorting and pagination. |
| `GET, PATCH, DELETE /subscriptions/:id` | Read, edit or remove an owned subscription. |
| `GET /dashboard/{summary,spending,upcoming-renewals}` | Currency totals, recorded spending and due dates. |
| `GET /activity`, `GET /savings`, `GET, PATCH /settings` | Paginated audit events, savings estimates and preferences. |
| `POST /tasks/cancel`, `GET /tasks/:id`, `GET /tasks/:id/events` | Start and read a simulation. |
| `POST /tasks/:id/{pause,resume,approve,reject,login,exit}` | Control the simulation. Approval and rejection require `approvalId`. |
| `POST /live-cancellations`, `GET /live-cancellations/subscriptions/:id` | Start or recover an authenticated live cancellation. |
| `POST /live-cancellations/:id/{poll,result,control}` | Coordinate the agent, task-specific browser tab and customer controls. |
| `POST, DELETE /demo/session`, `POST /demo/session/exit`, `POST /demo/reset` | Open, exit and reset anonymous demos. |
| `POST /webhooks/clerk` | Process signed identity lifecycle events. |

## Verification

Run `npm run typecheck`, `npm run lint`, `npm test`, and `npm run build` from the repository root. For Python integration tests, migrate a dedicated PostgreSQL test database and export `TEST_DATABASE_URL` in the shell. Run `python -m pytest` from `backend`. Those tests use local RSA-signed Clerk-shaped tokens and signed webhook fixtures.

Run `npx playwright install chromium` and `npm run test:e2e` from the root with the Python environment active. Playwright launches the local FastAPI and Next.js servers. Set `PLAYWRIGHT_API_EXTERNAL=1` to use an already-running API. Set `PLAYWRIGHT_USE_BUILD=1` to test an existing production build. The optional hosted Clerk browser test uses Clerk development keys and `CLERK_TEST_USER_EMAIL`.

The backend lives in `backend/untangle`, migrations in `backend/alembic`, the frontend API adapters in `src/services`, and the UI in `src/features`. The [local Chrome integration guide](docs/live-cancellation.md) covers the H API configuration, extension installation, fixture demo, and deployment.

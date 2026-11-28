# Live cancellation in the customer’s Chrome

Untangle uses the H Agents API for decisions and a Manifest V3 extension for local browser access. The backend starts an inline agent with custom tools and an empty environment list. The extension opens a task-specific provider tab in the same Chrome profile. Chrome can reuse an existing provider session, and the customer enters credentials or completes MFA directly on the provider page.

The left side contains Untangle’s activity and controls. Chrome displays the interactive provider site on the right when Split View is available. Older Chrome versions and windows that cannot split open the provider in an adjacent tab. Guests use the existing simulator.

## Configure the H backend

Set these values in the repository root `.env` for local work or on the existing Render FastAPI service:

| Variable | Value |
| --- | --- |
| `HAI_API_KEY` | An H Agents API key. Keep it server-side. |
| `HAI_API_BASE_URL` | `https://agp.eu.hcompany.ai` or `https://agp.hcompany.ai` for a US account. |
| `HAI_MODEL` | Optional model ID enabled on the account. Leave blank to use the API default. |
| `LIVE_PROVIDER_ORIGINS` | Comma-separated, exact eligible origins. When unset, only the two supported Amazon origins are eligible. Set `http://127.0.0.1:4173` for the local fixture. |

From the `backend` directory with the Python environment active, run:

```sh
python -m alembic upgrade head
python -m untangle.h_agents
```

The H check requests `GET /api/v2/agents` and prints a status without printing the key or account data. After deployment, `/api/v1/health` reports the result of that same check at startup. The first live session creation exercises the selected model and custom tools under your account. [H custom tools](https://hub.hcompany.ai/agents-api/custom-tools) · [H session creation](https://hub.hcompany.ai/agents-api/sessions/create)

## Build and connect the extension

1. From the root, run `npm ci` and `npm run extension:build`. The loadable package is in `extension/dist`.
2. In Chrome, open `chrome://extensions`, enable Developer mode, and select **Load unpacked**. Select `extension/dist` and copy its extension ID. Use Chrome 155+ for native Split View. [Tabs API](https://developer.chrome.com/docs/extensions/reference/api/tabs)
3. Sign in to Untangle and open an eligible subscription. Select **Cancel with Untangle**. Paste the extension ID if Untangle asks for it. You can preconfigure the public ID with `NEXT_PUBLIC_UNTANGLE_EXTENSION_ID` at the Next.js build. An unpacked ID may differ across machines.
4. Approve the provider origin in the extension’s permission window the first time, then choose **Start cancellation** again.

The packaged extension recognizes the existing Vercel origin and local development on port 3000. To add a custom app origin, set `UNTANGLE_APP_ORIGINS` before building the extension. Add provider grants through `UNTANGLE_PROVIDER_ORIGINS`. Each variable is a comma-separated list of exact origins. Allow the same app origin in the backend’s `APP_ORIGINS` and Clerk configuration. Only configured app origins can message the extension, and browser commands are scoped to the task tab.

## Demonstrate the full flow

1. Set `LIVE_PROVIDER_ORIGINS=http://127.0.0.1:4173` locally, then start Next.js and FastAPI using the [local setup](../README.md#local-setup).
2. From the repo root run `python -m http.server 4173 --bind 127.0.0.1 --directory extension/fixture`. This fixture has no account or paid subscription.
3. In an authenticated workspace, add a subscription with website `http://127.0.0.1:4173/`. Start live cancellation. Watch H request a page observation, navigate to **Manage membership**, and ask you to review the terms.
4. Click **Confirm cancellation** in the provider tab. In Untangle select **I confirmed on the provider site**. The fixture receipt should verify, the provider tab should close, and the subscription and savings forecast should refresh.
5. To test sign-in handoff, create a separate fixture subscription at `http://127.0.0.1:4173/sign-in.html`. Enter a dummy value in the fixture’s password field and select **I’m ready** in Untangle after the fixture opens the membership page.

For a real provider test, enable the exact provider origin on the backend and use an authorized account and the provider’s membership-management URL. The initial receipt checks recognize the local fixture and a limited set of English Amazon Prime confirmations. Provider layouts and wording can vary. Inspect the result in the provider tab if verification fails. Only automate final testing on subscriptions you intend to cancel.

## Deploy with the existing services

1. Deploy the updated FastAPI code to Render with the H settings above. The existing start command runs the additive Alembic migration before serving requests.
2. Keep Vercel’s `FASTAPI_URL` pointed at the Render service. Optionally configure `NEXT_PUBLIC_UNTANGLE_EXTENSION_ID` for a fixed demo build, then redeploy Next.js. Put the H key on Render.
3. Build and load the extension on the demo computer using the exact deployed app and provider origins. Run the fixture locally before enabling a real provider.

## Browser tool boundaries

The extension sends bounded, redacted visible page text and short-lived element references. Browser tools navigate permitted same-origin informational links, scroll, and highlight controls. Forms, ambiguous controls and the final cancellation click require manual interaction. H never receives cookies, typed credentials, raw HTML or browser history. Selected observations travel through FastAPI to H for inference. Verification requires a supported receipt after customer confirmation. Untangle distinguishes immediate cancellation, scheduled cancellation and renewal disabled. The savings metric is an annual forecast based on the recorded subscription cost.

## Test the extension

With ports 3000 and 4173 free, install Chrome for Testing with `npx playwright install chromium --no-shell`, then run `npm run extension:build` and `npm run extension:test`. The smoke test uses an isolated profile, the harmless fixture, and a test-only loopback permission. It exercises the extension without a Clerk account or an H API key. The authenticated backend test uses a simulated H transport to exercise ownership, tool-result handling, confirmation and savings updates.

# Live cancellation

## Build and connect the extension

1. From the repository root, run `npm ci` and `npm run extension:build`.
2. Open `chrome://extensions` in Chrome 116 or later and enable **Developer mode**.
3. Choose **Load unpacked**, select the repository?s `extension` directory, and copy the extension ID. If you already loaded that directory, choose **Reload**.
4. Sign in to Untangle, open a subscription, and select **Cancel with Untangle**. Enter the extension ID if prompted.
5. Select **Start cancellation** and approve access to the provider site in Chrome. Select **Start cancellation** again to pair and begin the task.

Pairing uses a short-lived, single-use ticket that binds the signed-in account, cancellation task, extension installation and provider tab. The extension connects directly to FastAPI over WSS in production and uses loopback port 8000 for local development. FastAPI checks the signed-in workspace before issuing the ticket. **Stop** ends browser access for that task. Chrome?s extension settings let you disable the extension or revoke site access. The extension leaves a reused provider tab open.

## Inspect and take over

Chrome 155+ opens the provider beside Untangle automatically when native Split View is available. Chrome opens a separate provider tab if it cannot split the window. The view-only mirror is available in that fallback.


- Open the provider tab, click the Untangle toolbar icon, and select **Share this tab with Untangle** in the side panel. Back in the dashboard, select **Watch provider tab**. Chrome supplies the video directly to the dashboard tab. FastAPI and H receive structured page evidence only.
- The dashboard labels live video and frozen snapshots separately. If capture is unavailable or Chrome stops supplying frames, use **Open provider tab**. Provider interaction, including sign-in, MFA and final confirmation, happens in that tab.
- After sign-in or a security check, select **Check and continue**. The extension reads the provider page again before H resumes. After making the final click, select **I confirmed on the provider site**. Untangle updates the subscription only after reading a recognizable provider receipt.
- Use the provider?s exact HTTPS billing URL if its home page redirects to a separate billing origin.

## Configure the H backend

Set these values in the repository root `.env` for local work or on the existing Render FastAPI service:

| Variable | Value |
| --- | --- |
| `HAI_API_KEY` | An H Agents API key. Keep it server-side. |
| `HAI_API_BASE_URL` | `https://agp.eu.hcompany.ai` or `https://agp.hcompany.ai` for a US account. |
| `HAI_MODEL` | Optional model ID enabled on the account. Leave blank to use the API default. |
| `LIVE_BROWSER_LOCAL_FIXTURE` | Set to `true` for the local HTTP fixture only. Live websites use HTTPS. |

From the `backend` directory with the Python environment active, run:

```sh
python -m alembic upgrade head
python -m untangle.h_agents
```

The H check requests `GET /api/v2/agents` and prints a status without printing the key or account data. After deployment, `/api/v1/health` reports the result of that same check at startup. The first live session creation exercises the selected model and custom tools under your account. [H custom tools](https://hub.hcompany.ai/agents-api/custom-tools) · [H session creation](https://hub.hcompany.ai/agents-api/sessions/create)

## Migration and verification

The dashboard starts new Chrome tasks through the paired extension. Browserbase code and configuration remain available for existing tasks and older clients while the hosted H workflow is verified. The Chrome bridge uses existing task storage, so it requires no new database migration.

Run `npm run extension:build` and `npm run extension:test` with a current Chrome for Testing build. Set `CHROMIUM_TEST_EXECUTABLE` to use a specific executable. The smoke test opens the actual side panel and checks that the dashboard receives pixels from the assigned provider tab.

From the backend directory, set `TEST_DATABASE_URL` to a migrated test database, `EXTENSION_TEST_NODE` to the Node executable, and `CHROMIUM_TEST_EXECUTABLE` to Chrome. Run `python -m pytest` to exercise real Chrome, FastAPI, PostgreSQL, the WebSocket and fixture H tool calls. A separate hosted H run requires an H key and a signed-in account.

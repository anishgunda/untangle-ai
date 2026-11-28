# Untangle AI Chrome Web Store submission

## First upload

Sign in to the [Chrome Web Store Developer Dashboard](https://chrome.google.com/webstore/devconsole). Register the publishing account if needed, complete the one-time fee, and enable two-step verification. Choose **Add new item**, upload the ZIP, and complete the listing, privacy, distribution, and test instructions. Submit the item for Google review. [Google’s publishing instructions](https://developer.chrome.com/docs/webstore/publish)

Build the ZIP from the root with `node extension/build.mjs --store`. Zip the contents of `.runtime/chrome-web-store/package` so `manifest.json` is at the archive root. The store build uses the production Untangle origin and requests provider access one HTTPS hostname at a time. It requires Chrome 155 for native Split View.

## Listing copy

**Name** Untangle AI

**Single purpose** Help the signed-in Untangle user navigate cancellation of a supported subscription in their own Chrome browser, with user control over the final action.

**Description**

Open a supported subscription provider beside Untangle AI using Chrome Split View. During a cancellation you start, the extension reads selected visible page text and shows you where to find membership options. Untangle shares redacted page details with H Company to guide the task. You can pause or stop at any time and complete sign-in and the final cancellation directly on the provider’s page.

Requires an Untangle AI account and Chrome 155 or later. Use the provider’s HTTPS billing or membership page. Cancellation verification depends on the provider’s confirmation screen.

**Website** https://untangle-ai-three.vercel.app

**Privacy URL** https://untangle-ai-three.vercel.app/privacy

## Permissions and privacy

| Permission | Use |
| --- | --- |
| `scripting` | Reads selected visible text and highlights or follows permitted informational controls in the task’s provider tab. |
| `storage` | Holds task-specific tab and tool results temporarily in Chrome session storage. |
| `alarms` | Clears the provider tab and task state if the task expires. |
| Optional HTTPS host permissions | Allows Untangle to request access at runtime for the specific hostname selected by the user. |
| External messages from Untangle | Lets the signed-in website start and control the user’s browser task. |

Disclose website content and browsing activity limited to the active provider task. Review the final Dashboard categories against the implementation and declare any data types the publisher handles. Explain the transfer of redacted page details to H Company for this task. Confirm the publisher’s privacy declarations in the Dashboard before submitting. [Chrome User Data FAQ](https://developer.chrome.com/docs/webstore/program-policies/user-data-faq)

## Reviewer instructions

Supply a dedicated Untangle test sign-in in the Dashboard’s private test-instructions field if review requires credentials. Use a subscription saved with a supported provider URL. Go to the subscription’s details, select **Cancel with Untangle**, review the disclosure, agree, and start the task. If the site requests sign-in or a security check, verify that Untangle waits for the user. Stop the task without submitting a real cancellation.

Once Google assigns the store item ID, set `NEXT_PUBLIC_UNTANGLE_EXTENSION_ID` in Vercel and redeploy. That lets Untangle detect the store installation without asking users to copy an extension ID. The store listing URL can then be used for the optional signup prompt.

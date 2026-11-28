import { providers } from "./config.js";

const host = document.querySelector<HTMLSelectElement>("#host")!;
const button = document.querySelector<HTMLButtonElement>("#allow")!;
const status = document.querySelector<HTMLElement>("#status")!;
for (const provider of providers) host.add(new Option(provider, provider));
const requested = new URL(location.href).searchParams.get("origin");
if (requested && providers.includes(requested)) host.value = requested;
document.querySelector<HTMLElement>("#extension-id")!.textContent = chrome.runtime.id;
button.addEventListener("click", async () => {
  const url = new URL(host.value);
  try {
    const granted = await chrome.permissions.request({ origins: [url.protocol + "//" + url.hostname + "/*"] });
    status.textContent = granted ? "Connected. Return to Untangle." : "Access was declined.";
  } catch {
    status.textContent = "Chrome could not grant access. Try again.";
  }
});

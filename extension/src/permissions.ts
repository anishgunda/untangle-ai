import { hostPattern, providerUrl } from "./provider.js";

const button = document.querySelector<HTMLButtonElement>("#allow")!;
const status = document.querySelector<HTMLElement>("#status")!;
const providers = new URL(location.href).searchParams.getAll("origin").flatMap(value => {
  const url = providerUrl(value);
  return url ? [url] : [];
});
document.querySelector<HTMLElement>("#host")!.textContent = providers.map(url => url.origin).join(", ") || "Start a cancellation in Untangle to choose a website.";
button.hidden = !providers.length;
document.querySelector<HTMLElement>("#extension-id")!.textContent = chrome.runtime.id;
button.addEventListener("click", async () => {
  if (!providers.length) return;
  try {
    const granted = await chrome.permissions.request({ origins: providers.map(hostPattern) });
    status.textContent = granted ? "Connected. Return to Untangle." : "Access was declined.";
  } catch {
    status.textContent = "Chrome could not grant access. Try again.";
  }
});

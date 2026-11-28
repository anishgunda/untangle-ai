import { hostPattern, providerUrl } from "./provider.js";

const button = document.querySelector<HTMLButtonElement>("#allow")!;
const status = document.querySelector<HTMLElement>("#status")!;
const provider = providerUrl(new URL(location.href).searchParams.get("origin") ?? "");
document.querySelector<HTMLElement>("#host")!.textContent = provider?.origin ?? "Start a cancellation in Untangle to choose a website.";
button.hidden = !provider;
document.querySelector<HTMLElement>("#extension-id")!.textContent = chrome.runtime.id;
button.addEventListener("click", async () => {
  if (!provider) return;
  try {
    const granted = await chrome.permissions.request({ origins: [hostPattern(provider)] });
    status.textContent = granted ? "Connected. Return to Untangle." : "Access was declined.";
  } catch {
    status.textContent = "Chrome could not grant access. Try again.";
  }
});

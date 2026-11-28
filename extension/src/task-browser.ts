import { inspectProvider, type Command, type Observation } from "./page.js";
import { providerUrl } from "./provider.js";

type Target = {tabId: number; origin: string; billingUrl?: string};

export async function inspectTab(run: Target, command: Command): Promise<Observation> {
  const tab = await chrome.tabs.get(run.tabId);
  if (tab.status === "loading" || !tab.url || tab.url === "about:blank") return {state: "stale"};
  if (new URL(tab.url).origin !== run.origin) return {state: "auth", reason: "outside_provider"};
  const [execution] = await chrome.scripting.executeScript({
    target: {tabId: run.tabId}, func: inspectProvider, args: [run.origin, command],
  });
  return execution?.result ?? {state: "stale"};
}

async function observeAfterMove(run: Target, command: Command) {
  for (const delay of [60, 120, 240, 400, 650]) {
    await new Promise(resolve => setTimeout(resolve, delay));
    const observation = await inspectTab(run, {id: command.id, tool: "observe_page"}).catch((): Observation => ({state: "stale"}));
    if (observation.state !== "stale") return observation;
  }
  return {state: "stale"} as const;
}

export async function runCommand(run: Target, command: Command): Promise<Observation> {
  if (command.tool === "open_billing" && run.billingUrl) {
    await chrome.tabs.update(run.tabId, {url: run.billingUrl});
    return observeAfterMove(run, command);
  }
  const direct = command.tool === "navigate_to_url";
  const action = direct ? {...command, tool: "click_element", directUrl: command.url} : command;
  const result = await inspectTab(run, action);
  if (result.nextUrl) {
    const next = providerUrl(result.nextUrl);
    if (!next || next.origin !== run.origin || command.control?.destination !== next.pathname ||
        (direct && next.href !== command.url)) return {state: "blocked"};
    await chrome.tabs.update(run.tabId, {url: next.href});
    return observeAfterMove(run, command);
  }
  if (result.state === "ok" && ["scroll_page", "click_element"].includes(action.tool)) {
    return observeAfterMove(run, command);
  }
  if (result.state === "stale" && ["observe_page", "verify_cancellation"].includes(command.tool)) {
    return observeAfterMove(run, command);
  }
  return result;
}

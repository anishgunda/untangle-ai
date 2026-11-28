import { apps, providers } from "./config.js";
import { inspectProvider, type Command, type Observation } from "./page.js";

type Run = {
  tabId: number; openerId: number; app: string; origin: string; capability: string;
  expiresAt: number; split: boolean; suspended: boolean; closed?: boolean; answers: Record<string, Observation>;
};
const prefix = "task:";
const running = new Map<string, Promise<unknown>>();
const uuid = /^[a-f0-9-]{36}$/;
const text = (value: unknown): string => typeof value === "string" ? value : "";
const read = async (key: string) => (await chrome.storage.session.get(key))[key] as Run | undefined;
const write = (key: string, run: Run) => chrome.storage.session.set({ [key]: run });
function hostPattern(origin: string) {
  const url = new URL(origin);
  return url.protocol + "//" + url.hostname + "/*";
}

function commandFrom(value: unknown): Command {
  if (!value || typeof value !== "object") throw Error("Invalid browser action.");
  const cmd = value as Record<string, unknown>;
  if (!/^[\w:.-]{1,150}$/.test(text(cmd.id))) throw Error("Invalid browser action ID.");
  const id = text(cmd.id);
  const tool = cmd.tool;
  if (tool === "observe_page" || tool === "verify_cancellation") return { id, tool };
  if ((tool === "click_element" || tool === "highlight_element") && /^[a-f0-9-]{36}:\d{1,2}$/.test(text(cmd.element))) {
    return { id, tool, element: text(cmd.element) };
  }
  if (tool === "scroll_page" && (cmd.direction === "up" || cmd.direction === "down")) return { id, tool, direction: cmd.direction };
  throw Error("This browser action is unavailable.");
}

async function close(key: string, run: Run) {
  if (!run.closed) await chrome.tabs.remove(run.tabId).catch(() => undefined);
  await chrome.storage.session.remove(key);
  await chrome.alarms.clear(key);
}

async function handle(msg: Record<string, unknown>, sender: ExternalSender, app: string) {
  const tab = sender.tab!;
  const opener = tab.id!;
  if (msg.type === "ping") return { splitSupported: typeof chrome.tabs.createSplit === "function" };
  const url = msg.type === "start" || msg.type === "permission" ? new URL(text(msg.url)) : null;
  if (url && (!providers.includes(url.origin) || url.username || url.password || url.search || url.hash ||
      url.origin === app || (url.protocol !== "https:" && (url.origin !== "http://127.0.0.1:4173" ||
        !["localhost", "127.0.0.1"].includes(new URL(app).hostname))))) {
    throw Error("This provider origin is not configured in the extension.");
  }
  if (url && msg.type === "permission") {
    if (await chrome.permissions.contains({ origins: [hostPattern(url.origin)] })) return { permission: true };
    const target = new URL(chrome.runtime.getURL("permissions.html"));
    target.searchParams.set("origin", url.origin);
    await chrome.windows.create({ url: target.href, type: "popup", width: 390, height: 360 });
    return { permission: false };
  }
  const task = text(msg.taskId);
  const capability = text(msg.capability);
  if (!uuid.test(task) || !/^[a-f0-9]{64}$/.test(capability)) throw Error("Invalid task authorization.");
  const key = prefix + task;
  const prior = await read(key);
  if (prior && (prior.openerId !== opener || prior.app !== app || prior.capability !== capability)) {
    throw Error("This task belongs to another Untangle tab.");
  }
  if (prior && msg.type === "close") {
    await close(key, prior);
    return {};
  }
  if (!prior && msg.type === "close") return {};
  if (msg.type === "start" && url) {
    if (prior) {
      if (prior.closed || prior.expiresAt <= Date.now()) throw Error("The provider tab is closed or expired. Stop the task and start again.");
      return { split: prior.split };
    }
    const expiresAt = Date.parse(text(msg.expiresAt));
    if (!Number.isFinite(expiresAt) || expiresAt <= Date.now() || expiresAt > Date.now() + 16 * 60_000) throw Error("The task grant expired.");
    if (!await chrome.permissions.contains({ origins: [hostPattern(url.origin)] })) throw Error("Grant provider access first.");
    const params = { url: url.href, windowId: tab.windowId, openerTabId: opener, index: tab.index + 1 };
    let providerTab: ChromeTab;
    let split = false;
    if (typeof chrome.tabs.createSplit === "function") {
      try {
        providerTab = await chrome.tabs.create({ ...params, active: false, splitWithTabId: opener });
        split = (providerTab.splitViewId ?? -1) >= 0;
      } catch {
        providerTab = await chrome.tabs.create({ ...params, active: true });
      }
    } else {
      providerTab = await chrome.tabs.create({ ...params, active: true });
    }
    if (providerTab.id === undefined) throw Error("Chrome did not return a provider tab.");
    await write(key, { tabId: providerTab.id, openerId: opener, app, origin: url.origin, capability,
      expiresAt, split, suspended: false, answers: {} });
    chrome.alarms.create(key, { when: expiresAt });
    return { split };
  }
  if (!prior || prior.closed || prior.expiresAt <= Date.now()) throw Error("The provider tab is closed or expired.");
  if (msg.type === "focus") {
    await chrome.tabs.update(prior.tabId, { active: true });
    return {};
  }
  if (msg.type === "suspend" || msg.type === "resume") {
    prior.suspended = msg.type === "suspend";
    await write(key, prior);
    return {};
  }
  if (msg.type !== "execute") throw Error("Unknown browser request.");
  if (prior.suspended) throw Error("Browser controls are paused.");
  const command = commandFrom(msg.command);
  const answerKey = "_" + command.id;
  if (Object.hasOwn(prior.answers, answerKey)) return prior.answers[answerKey];
  if (Object.keys(prior.answers).length >= 100) throw Error("The browser action limit was reached.");
  // Reserve before execution to avoid repeating a navigation after worker interruption.
  prior.answers[answerKey] = { state: "error" };
  await write(key, prior);
  let answer: Observation;
  try {
    const [result] = await chrome.scripting.executeScript({ target: { tabId: prior.tabId },
      func: inspectProvider, args: [prior.origin, command] });
    answer = result?.result ?? { state: "error" };
  } catch {
    const existing = await chrome.tabs.get(prior.tabId).catch(() => null);
    answer = { state: existing ? "auth" : "error" };
  }
  prior.suspended = answer.state === "auth";
  if (answer.state === "auth") delete prior.answers[answerKey];
  else prior.answers[answerKey] = answer;
  await write(key, prior);
  return answer;
}

chrome.runtime.onMessageExternal.addListener((value, sender, respond) => {
  const app = sender.origin ?? "";
  if (!apps.includes(app) || sender.tab?.id === undefined || sender.tab.incognito || sender.frameId !== 0 ||
      !sender.url || new URL(sender.url).origin !== app || !value || typeof value !== "object") {
    respond({ ok: false, error: "Unauthorized Untangle request." });
    return false;
  }
  const message = value as Record<string, unknown>;
  const key = prefix + text(message.taskId);
  const previous = running.get(key);
  const operation = (previous ?? Promise.resolve()).catch(() => undefined).then(() => handle(message, sender, app));
  running.set(key, operation);
  void operation.then(data => respond({ ok: true, data }),
    error => respond({ ok: false, error: error instanceof Error ? error.message : "Chrome request failed." }))
    .finally(() => { if (running.get(key) === operation) running.delete(key); });
  return true;
});

chrome.alarms.onAlarm.addListener(({ name }) => {
  if (name.startsWith(prefix)) void read(name).then(run => run && close(name, run));
});
chrome.tabs.onRemoved.addListener(id => {
  void chrome.storage.session.get().then(async values => {
    for (const key of Object.keys(values).filter(key => key.startsWith(prefix))) {
      const run = values[key] as Run;
      if (run.openerId === id) await close(key, run);
      else if (run.tabId === id && !run.closed) await write(key, { ...run, closed: true });
    }
  });
});

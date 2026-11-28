import { apps } from "./config.js";
import { inspectProvider, type Command, type Observation } from "./page.js";
import { hostPattern, providerUrl } from "./provider.js";

type Run = {
  tabId: number; openerId: number; app: string; origin: string; capability: string;
  expiresAt: number; split: boolean; suspended: boolean; closed?: boolean; answers: Record<string, Observation>;
  reused?: boolean; reusedSplitId?: number;
};
const prefix = "task:";
const running = new Map<string, Promise<unknown>>();
const uuid = /^[a-f0-9-]{36}$/;
const text = (value: unknown): string => typeof value === "string" ? value : "";
const read = async (key: string) => (await chrome.storage.session.get(key))[key] as Run | undefined;
const write = (key: string, run: Run) => chrome.storage.session.set({ [key]: run });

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
  if (!run.closed && !run.reused) await chrome.tabs.remove(run.tabId).catch(() => undefined);
  if (!run.closed && run.reusedSplitId !== undefined) {
    const tab = await chrome.tabs.get(run.tabId).catch(() => null);
    if (tab?.splitViewId === run.reusedSplitId) await chrome.tabs.unsplit?.(run.reusedSplitId).catch(() => undefined);
  }
  await chrome.storage.session.remove(key);
  await chrome.alarms.clear(key);
}

async function existingProviderTab(url: URL, opener: ChromeTab) {
  const tabs = await chrome.tabs.query({ windowId: opener.windowId, url: hostPattern(url) });
  const path = (value: string) => value.replace(/\/+$/, "");
  const matches = tabs.filter(tab => {
    if (tab.id === undefined || tab.id === opener.id || !tab.url || tab.incognito) return false;
    const current = new URL(tab.url);
    return current.origin === url.origin && path(current.pathname) === path(url.pathname);
  });
  if (matches.length !== 1) {
    throw Error("Open exactly one tab at " + url.origin + url.pathname + " in this Chrome window, then retry.");
  }
  return matches[0];
}

async function handle(msg: Record<string, unknown>, sender: ExternalSender, app: string) {
  const tab = sender.tab!;
  const opener = tab.id!;
  if (msg.type === "ping") return { splitSupported: typeof chrome.tabs.createSplit === "function", dynamicProviders: true, reuseProviderTab: true };
  const needsProvider = msg.type === "start" || msg.type === "permission";
  const url = needsProvider ? providerUrl(text(msg.url)) : null;
  if (needsProvider && (!url || (url.protocol !== "https:" && !["localhost", "127.0.0.1"].includes(new URL(app).hostname)))) {
    throw Error("Use an HTTPS link to the provider’s website.");
  }
  if (url && msg.type === "permission") {
    if (await chrome.permissions.contains({ origins: [hostPattern(url)] })) return { permission: true };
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
    if (!await chrome.permissions.contains({ origins: [hostPattern(url)] })) throw Error("Grant provider access first.");
    const params = { url: url.href, windowId: tab.windowId, index: tab.index + 1 };
    let providerTab: ChromeTab;
    let split = false;
    let reusedSplitId: number | undefined;
    const reused = msg.reuseProviderTab === true;
    if (reused) {
      providerTab = await existingProviderTab(url, tab);
      if (chrome.tabs.createSplit && chrome.tabs.unsplit && Math.abs(tab.index - providerTab.index) === 1) {
        const providerId = providerTab.id!;
        const pair: [number, number] = tab.index < providerTab.index ? [opener, providerId] : [providerId, opener];
        reusedSplitId = await chrome.tabs.createSplit(pair).catch(() => undefined);
        split = reusedSplitId !== undefined;
      }
    } else if (typeof chrome.tabs.createSplit === "function") {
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
      expiresAt, split, reused, reusedSplitId, suspended: false, answers: {} });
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

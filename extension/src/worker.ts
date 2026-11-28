import { apps } from "./config.js";
import { connected, disconnect, instance, observeOnRequest, pair } from "./bridge.js";
import { type Command, type Observation } from "./page.js";
import { inspectTab, runCommand } from "./task-browser.js";
import { hostPattern, providerUrl } from "./provider.js";

type Run = {
  tabId: number; openerId: number; app: string; origin: string; capability: string;
  expiresAt: number; paired?: boolean; suspended: boolean; closed?: boolean; answers: Record<string, Observation>;
  billingUrl?: string;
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
  if (tool === "observe_page" || tool === "open_billing" || tool === "verify_cancellation") return { id, tool };
  if ((tool === "click_element" || tool === "highlight_element") && /^[a-f0-9-]{36}:\d{1,2}$/.test(text(cmd.element))) {
    return { id, tool, element: text(cmd.element), control: cmd.control as Command["control"], expectedPath: text(cmd.expectedPath) };
  }
  if (tool === "scroll_page" && (cmd.direction === "up" || cmd.direction === "down")) return { id, tool, direction: cmd.direction };
  throw Error("This browser action is unavailable.");
}

async function close(key: string, run: Run) {
  disconnect(key);
  if (!run.closed) await chrome.tabs.remove(run.tabId).catch(() => undefined);
  await chrome.storage.session.remove(key + "/issued");
  await chrome.storage.session.remove(key);
  await chrome.alarms.clear(key);
}

const sameSplit = (a: ChromeTab, b: ChromeTab) => (a.splitViewId ?? -1) >= 0 && a.splitViewId === b.splitViewId;

async function openProvider(opener: ChromeTab, url: string, background: boolean) {
  const options = {url, windowId: opener.windowId, index: opener.index + 1, active: false};
  if (!background && chrome.tabs.createSplit && (opener.splitViewId ?? -1) < 0) {
    try {
      return await chrome.tabs.create({...options, splitWithTabId: opener.id});
    } catch {
      // A grouped, pinned, or detached tab can reject Split View.
    }
  }
  return chrome.tabs.create(options);
}

async function showProvider(run: Run) {
  const opener = await chrome.tabs.get(run.openerId);
  let provider = await chrome.tabs.get(run.tabId);
  if (sameSplit(opener, provider)) return {split: true};
  if (chrome.tabs.createSplit && (opener.splitViewId ?? -1) < 0 && (provider.splitViewId ?? -1) < 0 &&
      provider.windowId === opener.windowId) {
    try {
      if (Math.abs(provider.index - opener.index) !== 1) {
        provider = await chrome.tabs.move(run.tabId, {index: opener.index + Number(provider.index > opener.index)});
      }
      await chrome.tabs.createSplit(provider.index < opener.index ? [run.tabId, run.openerId] : [run.openerId, run.tabId]);
      return {split: true};
    } catch {
      // Fall back to the existing task tab if Chrome cannot pair these tabs.
    }
  }
  await chrome.tabs.update(run.tabId, {active: true});
  return {split: false};
}

async function browserStatus(key: string, run: Run) {
  const [opener, provider] = await Promise.all([chrome.tabs.get(run.openerId), chrome.tabs.get(run.tabId)]);
  return {split: sameSplit(opener, provider), connected: connected(key)};
}

async function handle(msg: Record<string, unknown>, sender: ExternalSender, app: string) {
  const tab = sender.tab!;
  const opener = tab.id!;
  if (msg.type === "ping") return { splitSupported: typeof chrome.tabs.createSplit === "function", dynamicProviders: true, protocol: 3, instance: await instance() };
  const needsProvider = msg.type === "start" || msg.type === "permission" || msg.type === "permission_status";
  const url = needsProvider ? providerUrl(text(msg.url)) : null;
  if (needsProvider && (!url || (url.protocol !== "https:" && !["localhost", "127.0.0.1"].includes(new URL(app).hostname)))) {
    throw Error("Use an HTTPS link to the provider’s website.");
  }
  if (url && msg.type === "permission_status") return { permission: await chrome.permissions.contains({origins:[hostPattern(url)]}) };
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
      return browserStatus(key, prior);
    }
    const expiresAt = Date.parse(text(msg.expiresAt));
    if (!Number.isFinite(expiresAt) || expiresAt <= Date.now() || expiresAt > Date.now() + 16 * 60_000) throw Error("The task grant expired.");
    if (!await chrome.permissions.contains({ origins: [hostPattern(url)] })) throw Error("Grant provider access first.");
    const providerTab = await openProvider(tab, url.href, msg.background === true);
    if (providerTab.id === undefined) throw Error("Chrome did not return a provider tab.");
    const billingUrl = providerUrl(text(msg.billingUrl));
    const run: Run = {tabId: providerTab.id, openerId: opener, app, origin: url.origin, capability,
      expiresAt, paired: msg.paired === true, billingUrl: billingUrl?.origin === url.origin ? billingUrl.href : url.href,
      suspended: false, answers: {}};
    await write(key, run);
    chrome.alarms.create(key, { when: expiresAt });
    return browserStatus(key, run);
  }
  if (msg.type === "reopen" && prior && !prior.closed) return {};
  if (msg.type === "reopen" && prior?.closed && prior.expiresAt > Date.now() && prior.billingUrl) {
    const fresh = await openProvider(tab, prior.billingUrl, msg.background === true);
    if (fresh.id === undefined) throw Error("Chrome could not reopen this task.");
    disconnect(key);
    await write(key, {...prior, tabId: fresh.id, closed: false, suspended: false});
    return {};
  }
  if (!prior || prior.closed || prior.expiresAt <= Date.now()) throw Error("The provider tab is closed or expired.");
  if (msg.type === "focus") return showProvider(prior);
  if (msg.type === "return_to_billing" && prior.billingUrl) {
    await chrome.tabs.update(prior.tabId, {url: prior.billingUrl});
    return {};
  }
  if (msg.type === "pair" && prior.paired) {
    await pair(key, prior, text(msg.ticket), text(msg.workspace));
    return {};
  }
  if (msg.type === "probe" && prior.paired) {
    await observeOnRequest(key, "probe");
    return {};
  }
  if (msg.type === "suspend" || msg.type === "resume") {
    prior.suspended = msg.type === "suspend";
    await write(key, prior);
    return {};
  }
  if (msg.type === "billing_ready" || msg.type === "receipt_ready") {
    const probe = await inspectTab(prior, {id: "handoff", tool: msg.type});
    return {ready: probe.ready === true};
  }
  if (msg.type === "review") {
    if (prior.suspended) throw Error("Finish provider sign-in first.");
    if (prior.paired) {
      await observeOnRequest(key, "review");
      return {};
    }
    return inspectTab(prior, {id: "review", tool: "observe_page"});
  }
  if (msg.type !== "execute" || prior.paired) throw Error("Unknown browser request.");
  if (prior.suspended) throw Error("Browser controls are paused.");
  const command = commandFrom(msg.command);
  const answerKey = "_" + command.id;
  if (Object.hasOwn(prior.answers, answerKey)) return prior.answers[answerKey];
  if (Object.keys(prior.answers).length >= 100) throw Error("The browser action limit was reached.");
  // Reserve before execution to avoid repeating a navigation after worker interruption.
  prior.answers[answerKey] = { state: "error" };
  await write(key, prior);
  const answer = await runCommand(prior, command).catch((): Observation => ({state:"stale"}));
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
    for (const key of Object.keys(values).filter(key => key.startsWith(prefix) && !key.includes("/"))) {
      const run = values[key] as Run;
      if (run.openerId === id) await close(key, run);
      else if (run.tabId === id && !run.closed) {
        disconnect(key);
        await write(key, {...run, closed: true});
      }
    }
  });
});

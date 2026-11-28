import {connected, disconnect, instance, pair, probe} from "./bridge.js";
import { apps } from "./config.js";

import { hostPattern, providerUrl } from "./provider.js";

type Run = {
  tabId: number; openerId: number; app: string; origin: string; capability: string;
  expiresAt: number; entryUrl?: string; suspended: boolean; closed?: boolean;
  reused?: boolean; reusedSplitId?: number;
};
const prefix = "task:";
const running = new Map<string, Promise<unknown>>();
const uuid = /^[a-f0-9-]{36}$/;
const text = (value: unknown): string => typeof value === "string" ? value : "";
const read = async (key: string) => (await chrome.storage.session.get(key))[key] as Run | undefined;
const write = (key: string, run: Run) => chrome.storage.session.set({ [key]: run });

async function close(key: string, run: Run) {
  if (!run.closed && !run.reused) await chrome.tabs.remove(run.tabId).catch(() => undefined);
  if (!run.closed && run.reusedSplitId !== undefined) {
    const tab = await chrome.tabs.get(run.tabId).catch(() => null);
    if (tab?.splitViewId === run.reusedSplitId) await chrome.tabs.unsplit?.(run.reusedSplitId).catch(() => undefined);
  }
  disconnect(key);
  await chrome.storage.session.remove(key + "/issued");
  await chrome.storage.session.remove("mirror:" + key.slice(5));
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
  if (msg.type === "ping") return { instance: await instance(), splitSupported: typeof chrome.tabs.createSplit === "function", batchSupported: true, dynamicProviders: true, reuseProviderTab: true };
  if (msg.type === "batchPermission") {
    if (!Array.isArray(msg.urls) || !msg.urls.length || msg.urls.length > 30) throw Error("Choose up to 30 providers.");
    const urls = msg.urls.map(value => providerUrl(text(value)));
    if (urls.some(url => !url)) throw Error("Every subscription needs a supported provider website.");
    const missing = [];
    for (const url of urls) {
      if (url && !await chrome.permissions.contains({origins:[hostPattern(url)]})) missing.push(url.origin);
    }
    if (!missing.length || msg.checkOnly === true) return {permission:!missing.length};
    const target = new URL("permissions.html", chrome.runtime.getURL(chrome.runtime.getManifest().background.service_worker));
    for (const origin of new Set(missing)) target.searchParams.append("origin", origin);
    await chrome.windows.create({url:target.href,type:"popup",width:450,height:430});
    return {permission:false};
  }
  const needsProvider = msg.type === "start" || msg.type === "permission";
  const url = needsProvider ? providerUrl(text(msg.url)) : null;
  if (needsProvider && (!url || (url.protocol !== "https:" && !["localhost", "127.0.0.1"].includes(new URL(app).hostname)))) {
    throw Error("Use an HTTPS link to the provider’s website.");
  }
  if (url && msg.type === "permission") {
    if (await chrome.permissions.contains({ origins: [hostPattern(url)] })) return { permission: true };
    const target = new URL(new URL("permissions.html", chrome.runtime.getURL(chrome.runtime.getManifest().background.service_worker)).href);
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
      let provider = await chrome.tabs.get(prior.tabId);
      const dashboard = await chrome.tabs.get(opener);
      let split = (provider.splitViewId ?? -1) >= 0 && provider.splitViewId === dashboard.splitViewId;
      if (!split && msg.batch === true && msg.background !== true && chrome.tabs.createSplit &&
          chrome.tabs.unsplit && dashboard.windowId === provider.windowId && (provider.splitViewId ?? -1) < 0) {
        try {
          const occupied = dashboard.splitViewId ?? -1;
          if (occupied >= 0) {
            const tasks = await chrome.storage.session.get();
            const sibling = Object.entries(tasks).find(([name,value]) =>
              /^task:[a-f0-9-]{36}$/.test(name) && (value as Run).openerId === opener &&
              (value as Run).reusedSplitId === occupied);
            if (!sibling) return {split, connected:connected(key)};
            await chrome.tabs.unsplit(occupied);
          }
          if (provider.index !== dashboard.index + 1) {
            provider = await chrome.tabs.move(provider.id!, {
              index: provider.index < dashboard.index ? dashboard.index : dashboard.index + 1,
            });
          }
          const splitId = await chrome.tabs.createSplit([opener, provider.id!]);
          await write(key,{...prior,reusedSplitId:splitId});
          split = true;
        } catch { /* The existing tab remains available as a fallback. */ }
      }
      return { split, connected: connected(key) };
    }
    const expiresAt = Date.parse(text(msg.expiresAt));
    if (!Number.isFinite(expiresAt) || expiresAt <= Date.now() || expiresAt > Date.now() + (msg.batch === true ? 24 * 60 + 1 : 16) * 60_000) throw Error("The task grant expired.");
    if (!await chrome.permissions.contains({ origins: [hostPattern(url)] })) throw Error("Grant provider access first.");
    const params = { url: url.href, windowId: tab.windowId, index: tab.index + 1 };
    let providerTab: ChromeTab;
    let split = false;
    let reusedSplitId: number | undefined;
    const reused = msg.reuseProviderTab === true;
    if (reused) {
      providerTab = await existingProviderTab(url, tab);
      const assigned = Object.entries(await chrome.storage.session.get()).some(([key,value]) =>
        /^task:[a-f0-9-]{36}$/.test(key) && !(value as Run).closed && (value as Run).tabId === providerTab.id);
      if (assigned) throw Error("That provider tab is already assigned to another cancellation.");
      if (chrome.tabs.createSplit && chrome.tabs.unsplit && Math.abs(tab.index - providerTab.index) === 1) {
        const providerId = providerTab.id!;
        const pair: [number, number] = tab.index < providerTab.index ? [opener, providerId] : [providerId, opener];
        reusedSplitId = await chrome.tabs.createSplit(pair).catch(() => undefined);
        split = reusedSplitId !== undefined;
      }
    } else if (msg.background !== true && chrome.tabs.createSplit && (tab.splitViewId ?? -1) < 0) {
      try {
        providerTab = await chrome.tabs.create({ ...params, active: false, splitWithTabId: opener });
        split = (providerTab.splitViewId ?? -1) >= 0;
        if (split) reusedSplitId = providerTab.splitViewId;
      } catch {
        providerTab = await chrome.tabs.create({ ...params, active: false });
      }
    } else {
      providerTab = await chrome.tabs.create({ ...params, active: false });
    }
    if (providerTab.id === undefined) throw Error("Chrome did not return a provider tab.");
    await write(key, { tabId: providerTab.id, openerId: opener, app, origin: url.origin, capability,
      expiresAt, entryUrl:url.href, reused, reusedSplitId, suspended: false });
    chrome.alarms.create(key, { when: expiresAt });
    return { split };
  }
  if (!prior || prior.closed || prior.expiresAt <= Date.now()) throw Error("The provider tab is closed or expired.");
  if (msg.type === "pair") {
    await pair(key,prior,text(msg.ticket),text(msg.workspace));
    return {};
  }
  if (msg.type === "probe") { await probe(key); return {}; }
  if (msg.type === "tabState") {
    const tab = await chrome.tabs.get(prior.tabId);
    const authorized = !!tab.url && new URL(tab.url).origin === prior.origin;
    const page = authorized ? new TextEncoder().encode(tab.url) : null;
    const revision = page ? Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", page))) : null;
    return { authorized, loading:tab.status === "loading", revision:revision?.join(".") };
  }
  if (msg.type === "mirror") {
    const provider = await chrome.tabs.get(prior.tabId);
    if (prior.suspended || provider.status === "loading" || !provider.url || new URL(provider.url).origin !== prior.origin) {
      throw Error("Open the provider tab to complete this step.");
    }
    const token = (await chrome.storage.session.get("mirror:" + task))["mirror:" + task] as {stream:string;until:number} | undefined;
    await chrome.storage.session.remove("mirror:" + task);
    if (!token || token.until < Date.now()) throw Error("Open the provider tab and click the Untangle extension icon to share its view.");
    return {stream:token.stream};
  }
  if (msg.type === "focus") {
    await chrome.tabs.update(prior.tabId, { active: true });
    return {};
  }
  if (msg.type === "suspend" || msg.type === "resume") {
    prior.suspended = msg.type === "suspend";
    await write(key, prior);
    return {};
  }
  throw Error("Only the authenticated extension bridge can execute browser actions.");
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
      else if (run.tabId === id && !run.closed) await write(key, { ...run, closed: true });
    }
  });
});

chrome.action.onClicked.addListener(tab => {
  if (tab.id !== undefined) void chrome.sidePanel.open({tabId:tab.id});
});

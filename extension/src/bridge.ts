import { inspectProvider } from "./structured.js";
import { providerUrl } from "./provider.js";
import type { Observation } from "./page.js";

export type Binding = {
  app: string; tabId: number; origin: string; capability: string; expiresAt: number;
  suspended: boolean; closed?: boolean; entryUrl?: string;
};
type Action = {id: string; tool: string; element?: string; url?: string; expectedPath?: string};
type Channel = {socket: WebSocket; ready: boolean; probe?: {resolve(): void; reject(error: Error): void}; busy: boolean};
const sockets = new Map<string, Channel>();
const hex = (bytes: ArrayBuffer) => Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2, "0")).join("");
let installation: Promise<string> | undefined;
function proof() {
  return installation ??= (async () => {
    const saved = (await chrome.storage.local.get("binding")).binding;
    if (typeof saved === "string") return saved;
    const secret = hex(crypto.getRandomValues(new Uint8Array(32)).buffer);
    await chrome.storage.local.set({binding: secret});
    return secret;
  })();
}
export async function instance() {
  return hex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(await proof())));
}
export function connected(key: string) { return sockets.get(key)?.ready === true; }
export function disconnect(key: string) { sockets.get(key)?.socket.close(); }
async function execute(run: Binding, cmd: Action): Promise<Observation> {
  const cachedRoute = cmd.tool === "open_cached_route";
  const fallback = cmd.tool === "open_provider_entry";
  if (!["observe_page","verify_cancellation","click_element","highlight_element","scroll_page","navigate_to_url","open_cached_route","open_provider_entry"].includes(cmd.tool)) return {state:"blocked"};
  const direct = cmd.tool === "navigate_to_url";
  const action = direct
    ? {...cmd, tool:"click_element", directUrl:cmd.url, showAction:true}
    : {...cmd, showAction:cmd.tool === "click_element"};
  const inspect = async (command: Action): ReturnType<typeof inspectProvider> => {
    const tab = await chrome.tabs.get(run.tabId);
    if (tab.status === "loading") return {state:"stale"};
    if (!tab.url || new URL(tab.url).origin !== run.origin) return {state:"auth", reason:"outside_provider"};
    const [value] = await chrome.scripting.executeScript({target:{tabId:run.tabId},func:inspectProvider,args:[run.origin,command]});
    return value?.result ?? {state:"stale"};
  };
  let previousUrl: string | undefined;
  let result = await inspect(cachedRoute || fallback ? {id:cmd.id,tool:"observe_page"} : action);
  if ((cachedRoute || fallback) && result.state !== "ok" && !(fallback && result.state === "auth")) return result;
  if (fallback && cmd.url !== run.entryUrl) return {state:"blocked"};
  const destination = cachedRoute || fallback ? cmd.url : result.nextUrl;
  if (destination) {
    const url = providerUrl(destination);
    if (!url || url.origin !== run.origin || url.search || url.hash || (direct && url.href !== cmd.url)) return {state:"blocked"};
    previousUrl = (await chrome.tabs.get(run.tabId)).url;
    if (previousUrl === url.href) return cachedRoute || fallback ? result : {state:"blocked"};
    await chrome.tabs.update(run.tabId, {url:url.href});
    result = {state:"ok"};
  }
  if ((result.state === "ok" && !result.observation_id) ||
      (result.state === "stale" && ["observe_page", "verify_cancellation"].includes(cmd.tool))) {
    for (const delay of [0, 150, 300, 500, 1000, 1500]) {
      if (delay) await new Promise(resolve => setTimeout(resolve, delay));
      if (previousUrl && (await chrome.tabs.get(run.tabId)).url === previousUrl) {
        result = {state:"stale"};
        continue;
      }
      result = await inspect({id:cmd.id,tool:"observe_page"}).catch(() => ({state:"stale"}));
      if (result.state !== "stale") break;
    }
  }
  return result;
}
export async function pair(key: string, run: Binding, ticket: string, workspace: string) {
  if (connected(key)) return;
  disconnect(key);
  const dev = ["localhost","127.0.0.1"].includes(new URL(run.app).hostname);
  const socket = new WebSocket(dev ? "ws://127.0.0.1:8000/ws/extension" : "wss://untangle-ai-api.onrender.com/ws/extension");
  const channel: Channel = {socket,ready:false,busy:true};
  sockets.set(key,channel);
  const secret = await proof();
  await new Promise<void>((resolve,reject) => {
    let timer: ReturnType<typeof setTimeout>;
    let deadline = setTimeout(() => socket.close(), 5000);
    const send = (data: object) => {
      clearTimeout(deadline);
      deadline = setTimeout(() => socket.close(), 12000);
      socket.send(JSON.stringify(data));
    };
    socket.onopen = () => send({task:key.slice(5),tab:run.tabId,provider:run.origin,capability:run.capability,workspace,ticket,proof:secret});
    socket.onclose = () => {
      clearTimeout(timer); clearTimeout(deadline);
      if (sockets.get(key) === channel) sockets.delete(key);
      const error = Error("Chrome disconnected. Reconnect from the cancellation workspace.");
      channel.probe?.reject(error); reject(error);
    };
    socket.onmessage = async event => {
      try {
        const message = JSON.parse(event.data);
        const current = (await chrome.storage.session.get(key))[key] as Binding | undefined;
        if (sockets.get(key) !== channel || !current || current.closed || current.expiresAt <= Date.now()) return socket.close();
        if (message.type === "command") {
          const cmd = message.command as Action;
          const isProbe = Boolean(channel.probe) && cmd.tool === "observe_page";
          let observation: Observation = {state:"stale"};
          if (!current.suspended || isProbe) {
            // A separate journal prevents concurrent suspension from being overwritten.
            const journal = key + "/issued";
            const seen = ((await chrome.storage.session.get(journal))[journal] ?? []) as string[];
            if (!seen.includes(cmd.id) && seen.length < 220) {
              await chrome.storage.session.set({[journal]:[...seen,cmd.id]});
              observation = await execute(current, cmd).catch(() => ({state:"stale"} as Observation));
            }
          }
          send({type:"result",id:cmd.id,observation});
        } else if (["connected","ack","idle"].includes(message.type)) {
          clearTimeout(deadline);
          channel.ready = true;
          channel.busy = false;
          if (message.type === "ack" && channel.probe) { channel.probe.resolve(); delete channel.probe; }
          resolve();
          clearTimeout(timer);
          timer = setTimeout(() => {
            if (!channel.busy && socket.readyState === WebSocket.OPEN) {channel.busy=true; send({type:"pull"});}
          }, 1200);
        } else socket.close();
      } catch { socket.close(); }
    };
  });
}
export async function probe(key: string) {
  const channel = sockets.get(key);
  if (!channel?.ready) throw Error("Reconnect the extension first.");
  for (let count=0; channel.busy && count<20; count++) await new Promise(resolve=>setTimeout(resolve,100));
  if (channel.busy) throw Error("Chrome is reading the provider page. Try again.");
  channel.busy=true;
  await new Promise<void>((ok,fail) => {
    const timeout=setTimeout(()=>channel.socket.close(),6000);
    channel.probe={resolve:()=>{clearTimeout(timeout);ok();},reject:error=>{clearTimeout(timeout);fail(error);}};
    channel.socket.send(JSON.stringify({type:"probe"}));
  });
}

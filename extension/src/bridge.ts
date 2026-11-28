import { bridgeUrl } from "./config.js";
import { runCommand } from "./task-browser.js";
import type { Command, Observation } from "./page.js";

export type Binding = {
  app: string; tabId: number; origin: string; capability: string; expiresAt: number;
  suspended: boolean; closed?: boolean; billingUrl?: string;
};
type Channel = {socket: WebSocket; ready: boolean; request?: {type: "probe" | "review"; resolve(): void; reject(error: Error): void}; busy: boolean};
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
export async function pair(key: string, run: Binding, ticket: string, workspace: string) {
  if (connected(key)) return;
  disconnect(key);
  const dev = ["localhost","127.0.0.1"].includes(new URL(run.app).hostname);
  const url = bridgeUrl || (dev ? "ws://127.0.0.1:8000/ws/extension" :
    run.app === "https://untangle-ai-three.vercel.app" ? "wss://untangle-ai-api.onrender.com/ws/extension" : "");
  if (!url) throw Error("Build the Untangle extension with the staging API URL.");
  const socket = new WebSocket(url);
  const channel: Channel = {socket,ready:false,busy:true};
  sockets.set(key,channel);
  const secret = await proof();
  await new Promise<void>((resolve,reject) => {
    let timer: ReturnType<typeof setTimeout>;
    let deadline = setTimeout(() => socket.close(), 5000);
    const send = (data: object) => {
      clearTimeout(deadline);
      deadline = setTimeout(() => socket.close(), 26000);
      socket.send(JSON.stringify(data));
    };
    socket.onopen = () => send({task:key.slice(5),tab:run.tabId,provider:run.origin,capability:run.capability,workspace,ticket,proof:secret});
    socket.onclose = () => {
      clearTimeout(timer); clearTimeout(deadline);
      if (sockets.get(key) === channel) sockets.delete(key);
      const error = Error("Chrome disconnected. Reconnect from the cancellation workspace.");
      channel.request?.reject(error); reject(error);
    };
    socket.onmessage = async event => {
      try {
        const message = JSON.parse(event.data);
        const current = (await chrome.storage.session.get(key))[key] as Binding | undefined;
        if (sockets.get(key) !== channel || !current || current.closed || current.expiresAt <= Date.now()) return socket.close();
        if (message.type === "command") {
          const cmd = message.command as Command;
          const isProbe = channel.request?.type === "probe" && cmd.id.startsWith("probe:");
          let observation: Observation = {state:"stale"};
          if (!current.suspended || isProbe) {
            // A separate journal prevents concurrent suspension from being overwritten.
            const journal = key + "/issued";
            const seen = ((await chrome.storage.session.get(journal))[journal] ?? []) as string[];
            if (!seen.includes(cmd.id) && seen.length < 220) {
              await chrome.storage.session.set({[journal]:[...seen,cmd.id]});
              observation = await runCommand(current, cmd).catch(() => ({state:"stale"} as Observation));
            }
          }
          send({type:"result",id:cmd.id,observation});
        } else if (["connected","ack","idle"].includes(message.type)) {
          clearTimeout(deadline);
          channel.ready = true;
          channel.busy = false;
          if (channel.request) {
            if (message.type === "ack") channel.request.resolve();
            else if (message.type === "idle") channel.request.reject(Error("The task is no longer waiting at this step."));
            delete channel.request;
          }
          resolve();
          clearTimeout(timer);
          timer = setTimeout(() => {
            if (!channel.busy && socket.readyState === WebSocket.OPEN) {channel.busy=true; send({type:"pull"});}
          }, 1000);
        } else socket.close();
      } catch { socket.close(); }
    };
  });
}
export async function observeOnRequest(key: string, type: "probe" | "review") {
  const channel = sockets.get(key);
  if (!channel?.ready) throw Error("Reconnect the extension first.");
  for (let count=0; channel.busy && count<20; count++) await new Promise(resolve=>setTimeout(resolve,100));
  if (channel.busy) throw Error("Chrome is reading the provider page. Try again.");
  channel.busy=true;
  await new Promise<void>((ok,fail) => {
    const timeout=setTimeout(()=>channel.socket.close(),6000);
    channel.request={type, resolve:()=>{clearTimeout(timeout);ok();},reject:error=>{clearTimeout(timeout);fail(error);}};
    channel.socket.send(JSON.stringify({type}));
  });
}

"use client";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { isTerminal } from "@/lib/task-status";
import { request } from "@/services/api";
import { liveCancellation, taskMessage, type LiveTask } from "./local-browser";

export const extensionId = process.env.NEXT_PUBLIC_UNTANGLE_EXTENSION_ID || "ajfdmilhhpblbjkbkkiochdloghnbomh";
export const api = "/api/v1/live-cancellations";
export type Price = {minor: number; cycle: string; currency: string; annualMinor: number};
export type Option = {kind: "cancel" | "downgrade" | "offer"; promotion?: string; plan: string; current: Price; next: Price | null;
  tier: string; loss: string; effective: string; commitment: string; account: string; offers: string[]; renewal: string};
export type WorkTask = LiveTask & {candidateId?: string; objective: string; prepared?: boolean; proposal?: Option;
  termsKey: string; launchUrl?: string};
const labels: Record<string,string> = {starting:"Connecting to H",running:"Reading provider options",waiting_for_login:"Provider needs attention",
  waiting_for_approval:"Review available",verifying:"Checking provider receipt",paused:"Paused",failed:"Needs verification",cancelled:"Stopped",
  immediate:"Cancelled",scheduled:"Cancellation scheduled",renewal_disabled:"Renewal stopped",already_inactive:"Already inactive",
  inspected:"Billing inspected",offer_accepted:"Offer accepted",downgrade_scheduled:"Downgrade scheduled"};

export async function prepare(task: WorkTask) {
  const local = task.browserMode !== "cloud";
  const observation = local ? await taskMessage<object>(extensionId, task, "review") : undefined;
  return request<WorkTask>(api + "/" + task.id + "/prepare", "POST", {capability: task.capability,
    terms: task.termsKey, observation: observation && {...observation, capability: task.capability, callId: "review"}});
}

export function BillingRow({name, task, running, attention, background, update}: {
  name: string; task: WorkTask; running: boolean; attention: boolean; background: boolean; update: (t: WorkTask) => void;
}) {
  const [error,setError] = useState("");
  const [preview,setPreview] = useState("");
  const current = useRef(task);
  current.current = task;
  const cloud = task.browserMode === "cloud";
  const terminal = isTerminal(task.status);
  const manual = task.status === "waiting_for_login" || task.status === "waiting_for_approval";
  const review = task.status === "waiting_for_approval" && (task.objective !== "inspect" || task.prepared);
  const watchLogin = ["AUTH_REQUIRED","UNSAFE_EXTERNAL_PAGE"].includes(task.blockedReason || "");
  useEffect(() => {
    if (!cloud || !task.browserReady || terminal || !attention) return;
    const controller = new AbortController();
    liveCancellation.preview(current.current,controller.signal).then(v=>setPreview(v.url)).catch(()=>{});
    return ()=>controller.abort();
  },[cloud,task.browserReady,terminal,attention]);
  useEffect(() => {
    if (!running || terminal || error || task.status === "paused") return;
    if (manual && (!attention || (task.status === "waiting_for_approval" && !review))) return;
    let active = true;
    let timer = 0;
    async function tick() {
      const old = current.current;
      try {
        let next: LiveTask;
        if (manual) {
          if (cloud || (!review && !watchLogin)) return;
          const signal = await taskMessage<{ready:boolean}>(extensionId,old,review ? "receipt_ready" : "billing_ready");
          if (!active) return;
          if (!signal.ready) { timer = window.setTimeout(tick,1200); return; }
          if (!review) await taskMessage(extensionId,old,"resume");
          next = await liveCancellation.control(old,review ? "approve" : "ready");
        } else {
          if (!cloud) await taskMessage(extensionId,old,"start",{url:old.launchUrl || old.providerUrl,billingUrl:old.providerUrl,expiresAt:old.expiresAt,background});
          if (!active) return;
          next = await liveCancellation.poll(old);
          if (active && !cloud && next.command) {
            const obs = await taskMessage<object>(extensionId,next,"execute",{command:next.command});
            if (!active) return;
            next = await liveCancellation.result(next,next.command,obs);
          }
        }
        if (!active) return;
        update(next as WorkTask);
        if (isTerminal(next.status)) {
          if (!cloud && next.status === "completed") await taskMessage(extensionId,next,"close").catch(()=>{});
          return;
        }
        timer = window.setTimeout(tick,1800);
      } catch (e) { if (active) setError((e as Error).message); }
    }
    timer = window.setTimeout(tick,150);
    return ()=>{active=false;window.clearTimeout(timer);};
  },[running,terminal,error,task.id,task.status,attention,review,manual,watchLogin,cloud,background,update]);

  async function act(action:"ready"|"stop"|"approve"|"pause"|"resume"|"focus") {
    try {
      if (action === "focus") { await taskMessage(extensionId,task,"focus"); return; }
      if (!cloud && action === "ready") {
        if (watchLogin && !(await taskMessage<{ready:boolean}>(extensionId,task,"billing_ready")).ready) throw Error("Open the signed-in billing page first.");
        await taskMessage(extensionId,task,"resume");
      }
      const next = await liveCancellation.control(task,action);
      if (!cloud && action === "stop") await taskMessage(extensionId,task,"close").catch(()=>{});
      update(next as WorkTask); setError("");
    } catch(e) {setError((e as Error).message);}
  }
  return <section className="panel page-stack"><header><strong>{name}</strong><p role="status">{labels[task.outcome || task.status] || task.status}</p></header>
    {attention && manual && <><p>{task.status === "waiting_for_login" ? "Finish the step on the provider page. Sign-in and security codes stay there." :
      review ? "Review the provider’s terms and make the final click on its page." : "The provider’s terms are ready for your proposal."}</p>
      {review && <p>{task.approval?.message} {task.proposal?.plan || task.discovery?.fields.plan_name?.display} {task.proposal?.account || task.discovery?.fields.account_alias?.display} {task.proposal?.loss || task.discovery?.fields.cancellation_terms?.display} {task.proposal?.effective}</p>}
      {!cloud && (review || task.status === "waiting_for_login") && <Button onClick={()=>void act("focus")}>Open provider tab</Button>}
      {task.status === "waiting_for_login" && <Button onClick={()=>void act("ready")}>Resume from billing</Button>}
      {!cloud && review && <details><summary>Provider confirmation unclear?</summary><p>Untangle can inspect the current state without submitting the change again.</p><Button onClick={()=>void act("approve")}>Inspect current state</Button></details>}
      {cloud && review && <Button onClick={()=>void act("approve")}>Check provider receipt</Button>}</>}
    {attention && preview && !terminal && <iframe title={name+" billing page"} src={preview} sandbox="allow-scripts allow-same-origin allow-forms" style={{width:"100%",height:460}} inert={!manual}/>}
    {error && <p role="alert">{error} {!cloud && error.toLowerCase().includes("closed") && <Button onClick={()=>void taskMessage(extensionId,task,"reopen").then(()=>setError(""),e=>setError(e.message))}>Reopen billing tab</Button>} <Button onClick={()=>setError("")}>Retry connection</Button></p>}
    <details><summary>Activity and controls</summary>{task.events.map((e,i)=><p key={i}>{e.message}</p>)}
      {!terminal && <Button onClick={()=>void act("stop")}>Stop this task</Button>}
      {(task.status==="running"||task.status==="paused") && <Button onClick={()=>void act(task.status==="paused"?"resume":"pause")}>{task.status==="paused"?"Resume":"Pause"}</Button>}
    </details></section>;
}

"use client";
import Link from "next/link";
import {useCallback, useEffect, useRef, useState} from "react";
import {useQuery} from "@tanstack/react-query";
import {Button} from "@/components/ui/button";
import {useWorkspace} from "@/hooks/workspace";
import {isTerminal} from "@/lib/task-status";
import {request} from "@/services/api";
import {browserMessage, liveCancellation} from "./local-browser";
import {recommendedChanges, requestedFeatures} from "./budget";
import {api, BillingRow, extensionId, prepare, type WorkTask} from "./billing-run";

type Target = {id:string;provider:string;url:string;receiptDetails?:string;tracked?:boolean};
type Work = {tasks:WorkTask[]; candidates:Target[]; cloud:boolean; fixture:boolean; h:boolean; receipt:boolean};
type Batch = {ids:string[]; target:string; preferences:string; protected:string[]; omitted:string[]; included:string[]; reviewQueue:string[]; currency:string};
const initialBatch = {ids:[],target:"60",preferences:"",protected:[],omitted:[],included:[],reviewQueue:[],currency:"GBP"};
const periods:Record<string,number> = {weekly:52,monthly:12,quarterly:4,yearly:1};
const cash = (minor:number, currency:string)=>new Intl.NumberFormat("en-GB",{style:"currency",currency}).format(minor/100);
const toolId = (t:WorkTask)=>t.candidateId || t.subscriptionId;
const fixtureNames = ["Video Plus","Design Pro","Music","Cloud Backups"];
const emptyTargets: Target[] = [];

export function BillingWork({budget,initial}: {budget:boolean;initial?:string}) {
  const {data,refresh} = useWorkspace();
  const [tasks,setTasks] = useState<WorkTask[]>([]);
  const [batch,setBatch] = useState<Batch>(initialBatch);
  const [chosen,setChosen] = useState<string[]|null>(initial?[initial]:null);
  const [mode,setMode] = useState<"extension"|"cloud"|null>(null);
  const installation = useRef<string>(null);
  const [name,setName] = useState("");
  const [url,setUrl] = useState("");
  const [channel,setChannel] = useState("direct");
  const [receipt,setReceipt] = useState("");
  const [notice,setNotice] = useState("");
  const [busy,setBusy] = useState(false);
  const [ready,setReady] = useState(false);
  const launched = useRef(false);
  const storeKey = "untangle.billing."+(budget?"budget":initial||"direct");
  const work = useQuery({queryKey:["billing-work"],queryFn:()=>request<Work>(api+"/work"),enabled:data?.mode==="account",refetchOnWindowFocus:false});
  const tracked:Target[] = (data?.subscriptions || []).filter(s=>s.status==="active"&&s.autoRenew).map(s=>({id:s.id,provider:s.provider,url:s.website,tracked:true}));
  const targets = [...tracked,...(work.data?.candidates||emptyTargets)];
  const update = useCallback((task:WorkTask)=>{
    setTasks(all=>[...all.filter(t=>t.id!==task.id),task]);
  },[]);
  useEffect(()=>{
    setReady(false);
    try { const saved=sessionStorage.getItem(storeKey); if(saved) setBatch({...initialBatch,...JSON.parse(saved)}); } catch {}
    setReady(true);
  },[storeKey]);
  useEffect(()=>{ if(ready) sessionStorage.setItem(storeKey,JSON.stringify(batch)); },[batch,ready,storeKey]);
  useEffect(()=>{ if(work.data) setTasks(work.data.tasks); },[work.data]);
  const ping = useCallback(async()=>{
    try {
      const reply = await browserMessage<{protocol:number; instance?:string}>(extensionId,{type:"ping"});
      if (reply.protocol!==3 || !reply.instance) throw Error("Update the Untangle extension to 0.4.0.");
      installation.current=reply.instance;
      setMode("extension");return true;
    } catch {return false;}
  },[]);
  useEffect(()=>{ void ping(); },[ping]);
  const active = batch.ids.map(id=>tasks.find(t=>t.id===id)).filter((t):t is WorkTask=>!!t);
  const terminalCount = active.filter(t=>isTerminal(t.status)).length;
  useEffect(()=>{if(terminalCount) void refresh();},[terminalCount,refresh]);
  const building = active.filter(t=>["running","starting","verifying"].includes(t.status));
  const attention = active.find(t=>t.prepared && !isTerminal(t.status)) || active.find(t=>t.status==="waiting_for_login")
    || active.find(t=>t.status==="waiting_for_approval" && t.objective==="cancel");
  function protectedTarget(t:Target) {
    const words=batch.preferences.toLowerCase().match(/[a-z]{3,}/g)?.filter(w=>!["keep","and","the","with","please","protect","want","must","features"].includes(w)) || [];
    return batch.protected.includes(t.id) || words.some(w=>t.provider.toLowerCase().includes(w) || (w==="music" && /spotify|tidal/i.test(t.provider)));
  }
  const options = active.filter(t=>t.status==="waiting_for_approval"&&t.proposal&&t.objective==="inspect");
  const forbidden=(t:WorkTask)=>{
    const service=targets.find(x=>x.id===toolId(t));
    if(service && protectedTarget(service)) return true;
    const loss=(t.proposal?.loss||"").toLowerCase();
    return (batch.preferences.toLowerCase().match(/[a-z]{4,}/g)||[]).some(w=>loss.includes(w));
  };
  const eligible = options.filter(t=>!forbidden(t)&&t.proposal?.current.currency===batch.currency);
  function edit(p:Partial<Batch>) {setBatch(old=>({...old,...p}));}
  async function run(fn:()=>Promise<void>) {
    setBusy(true);setNotice("");
    try {await fn();} catch(e){setNotice((e as Error).message);} finally {setBusy(false);}
  }
  async function add(provider=name, via=channel, manual=url) {
    if(!provider.trim()) throw Error("Enter a provider name.");
    const route = await request<{url:string|null;source:string;requiresConfirmation?:boolean}>(api+"/route","POST",{provider,channel:via});
    if(route.requiresConfirmation) {
      setChannel("google_play");setUrl(route.url || "");
      throw Error("Cognee found Google Play as a possible billing partner. Check your receipt and continue only if Google Play bills this subscription.");
    }
    if(via==="partner_lookup" && !route.url) throw Error(route.source);
    const billing=manual.trim()||route.url;
    if(!billing) throw Error("Enter the official management URL for the company that bills you.");
    if(via==="google_play") setNotice("Billing is managed through Google Play ("+route.source+").");
    const entry=await request<Target>(api+"/candidates","POST",{provider:provider.trim(),url:billing,receiptDetails:receipt||undefined});
    setChosen(prev=>budget?[...new Set([...(prev ?? tracked.map(t=>t.id)),entry.id])]:[entry.id]);
    return entry;
  }
  async function start(selected:Target[]) {
    if(!mode || !selected.length) throw Error("Choose a provider and browser first.");
    if(!work.data?.h) throw Error("The H service is unavailable. Check the server configuration.");
    const pairing = mode==="extension" ? {extension:extensionId,instance:installation.current} : undefined;
    if(pairing && !pairing.instance) throw Error("Connect the Untangle Chrome extension.");
    const destinations = new Map<string,string>();
    for(const target of selected) {
      let dest=target.url;
      if(target.tracked && (!dest || (selected.length===1 && (channel!=="direct" || url.trim())))) {
        const route=await request<{url:string|null;requiresConfirmation?:boolean;source:string}>(api+"/route","POST",{provider:target.provider,channel});
        if(route.requiresConfirmation){setChannel("google_play");setUrl(route.url||"");throw Error("Check that Google Play bills this account, then continue.");}
        dest=url.trim()||route.url||"";
      } else if (target.tracked) {
        dest=(await liveCancellation.current(target.id)).providerUrl || dest;
      }
      if(!dest) throw Error("Enter the biller’s management URL for "+target.provider+".");
      destinations.set(target.id,dest);
      if(mode==="extension") {
        const access=await browserMessage<{permission:boolean}>(extensionId,{type:"permission",url:dest});
        if(!access.permission) {
          setNotice("Allow site access so Untangle can read billing terms in its task tab.");
          let granted=false;
          for(let attempt=0;attempt<40 && !granted;attempt++) {
            await new Promise(resolve=>window.setTimeout(resolve,1000));
            granted=(await browserMessage<{permission:boolean}>(extensionId,{type:"permission_status",url:dest})).permission;
          }
          if(!granted) throw Error("Site access is still pending. Grant access and start again.");
          setNotice("");
        }
      }
    }
    for(const target of selected) {
      const task=await request<WorkTask>(api,"POST",{[target.tracked?"subscriptionId":"candidateId"]:target.id,browserMode:mode,pairing,
        billingUrl:target.tracked?destinations.get(target.id):undefined,objective:budget?(protectedTarget(target)?"balance":"inspect"):"cancel"});
      update(task);
      setBatch(old=>({...old,ids:[...new Set([...old.ids,task.id])]}));
    }
  }
  const trackedStart = useRef<()=>Promise<void>>(async()=>{});
  trackedStart.current=()=>run(async()=>{
    const prior=work.data?.tasks.find(t=>toolId(t)===initial&&!isTerminal(t.status));
    if(prior) {edit({ids:[prior.id]});return;}
    const item=targets.find(t=>t.id===initial); if(item) await start([item]);
  });
  useEffect(()=>{ if(initial&&ready&&work.data&&mode==="extension"&&!batch.ids.length&&!launched.current) {
    launched.current=true;void trackedStart.current();
  } },[initial,ready,work.data,mode,batch.ids.length]);
  let annual=0,unknown=0;
  for(const t of active) {
    if(t.proposal?.current.currency===batch.currency) annual+=t.proposal.current.annualMinor;
    else {
      const fields=t.discovery?.fields;
      const amount=fields?.price?.display, period=periods[fields?.billing_frequency?.raw.toLowerCase()||""];
      if(amount && /^\d+(?:\.\d{1,2})?$/.test(amount)&&period&&fields?.currency?.display===batch.currency)
        annual+=Math.round(Number(amount)*100)*period;
      else unknown++;
    }
  }
  const saving=(t:WorkTask)=>t.proposal!.current.annualMinor-(t.proposal!.next?.annualMinor||0);
  const confirmed=active.filter(t=>t.status==="completed"&&t.proposal?.current.currency===batch.currency&&["immediate","scheduled","renewal_disabled","downgrade_scheduled","offer_accepted"].includes(t.outcome||"")).reduce((n,t)=>n+saving(t),0);
  const recommended=recommendedChanges(eligible.map(t=>({id:t.id,annualMinor:saving(t),endsService:t.proposal?.kind==="cancel"})),
    annual-confirmed-Math.round(Number(batch.target)*100)*12);
  const approved=eligible.filter(t=> !batch.omitted.includes(t.id) && (recommended.has(t.id)||batch.included.includes(t.id)||t.prepared));
  const requested=requestedFeatures(batch.preferences);
  const unresolved=requested.filter(term=>!targets.some(t=>protectedTarget(t) &&
    (t.provider.toLowerCase().includes(term) || term==="music" && /spotify|tidal/i.test(t.provider))) &&
    !active.some(t=>t.proposal?.loss.toLowerCase().includes(term)));
  const projected=(annual-confirmed-approved.reduce((n,t)=>n+saving(t),0))/12;
  const nextReview=batch.reviewQueue.find(id=>options.some(t=>t.id===id));
  const preparing=useRef(false);
  const handleReview=useRef<()=>Promise<void>>(async()=>{});
  handleReview.current=async()=>{
    const task=options.find(t=>t.id===nextReview);
    if(!task || task.prepared || preparing.current || unresolved.length || !approved.includes(task)) return;
    preparing.current=true;
    try {
      const next=await prepare(task);
      update(next);
      if(!next.prepared) {edit({reviewQueue:[]});setNotice("The provider’s terms changed. Review the updated proposal.");}
      else if(next.browserMode!=="cloud") await browserMessage(extensionId,{type:"focus",taskId:next.id,capability:next.capability});
    } catch(e){edit({reviewQueue:[]});setNotice((e as Error).message);}
    finally {preparing.current=false;}
  };
  const pendingConfirmation=active.some(t=>t.status==="verifying" || (t.prepared&&!isTerminal(t.status)));
  useEffect(()=>{if(nextReview&&!pendingConfirmation)void handleReview.current();},[nextReview,pendingConfirmation]);
  const picks=chosen ?? (budget?tracked.map(t=>t.id):[]);
  if(data?.mode==="demo") return <section className="panel"><h1>Guest simulation</h1><p>Sign in to inspect provider billing pages with H.</p><Link href="/sign-in">Sign in</Link> · <Link href="/subscriptions">Open simulated subscriptions</Link></section>;
  return <div className="page-stack"><Link className="back-link" href="/dashboard">Dashboard</Link><h1>{budget?"Lower my monthly spend":"Cancel a subscription"}</h1>
    {work.error && <p role="alert">{work.error.message}</p>}
    {notice && <p role="alert" className="approval-card">{notice}</p>}
    {!active.length && tasks.some(t=>!isTerminal(t.status)) && <section className="panel"><h2>In progress</h2>{tasks.filter(t=>!isTerminal(t.status)).map(t=><Button key={t.id} onClick={()=>edit({ids:[t.id]})}>Resume {targets.find(x=>x.id===toolId(t))?.provider || "provider task"}</Button>)}</section>}
    {!active.length && <section className="panel page-stack">
      {budget && <><label className="field">Monthly target<input type="number" min="0" step=".01" value={batch.target} onChange={e=>edit({target:e.target.value})}/></label>
        <label className="field">Currency<select value={batch.currency} onChange={e=>edit({currency:e.target.value})}>{["GBP","USD","EUR"].map(v=><option key={v}>{v}</option>)}</select></label>
        <label className="field">What should we keep?<input placeholder="Keep my music and cloud backups" value={batch.preferences} onChange={e=>edit({preferences:e.target.value})}/></label></>}
      {targets.map(t=><div className="button-row" key={t.id}><label><input type={budget?"checkbox":"radio"} name="provider" checked={picks.includes(t.id)}
        onChange={e=>setChosen(budget?(e.target.checked?[...picks,t.id]:picks.filter(i=>i!==t.id)):[t.id])}/> {t.provider}</label>
        {budget && <label><input type="checkbox" checked={protectedTarget(t)} onChange={e=>edit({protected:e.target.checked?[...batch.protected,t.id]:batch.protected.filter(i=>i!==t.id)})}/> Keep</label>}</div>)}
      <label className="field">Provider name<input value={name} onChange={e=>setName(e.target.value)} placeholder="e.g. Spotify"/></label>
      <label className="field">Billed by<select value={channel} onChange={e=>setChannel(e.target.value)}><option value="direct">Provider directly</option><option value="google_play">Google Play</option><option value="partner_lookup">Find a billing partner with Cognee</option><option value="other">Another biller</option>{work.data?.fixture&&<option value="fixture">Controlled provider fixture</option>}</select></label>
      <label className="field">Billing URL, if needed<input type="url" value={url} onChange={e=>setUrl(e.target.value)} /></label>
      {budget && name && <Button disabled={busy} onClick={()=>void run(async()=>{await add();await work.refetch();setName("");setUrl("");setReceipt("");})}>Add provider</Button>}
      {budget && work.data?.fixture && <Button onClick={()=>void run(async()=>{for(const n of fixtureNames) await add(n,"fixture","");await work.refetch();})} disabled={busy}>Use four controlled fixture accounts</Button>}
      <details><summary>Import a receipt</summary>{work.data?.receipt?<><p>AWS Textract processes this file. Untangle keeps no copy. Check the merchant and amount before adding a candidate.</p>
        <input aria-label="Choose receipt for AWS" type="file" accept="image/png,image/jpeg,application/pdf" onChange={e=>{const file=e.target.files?.[0];if(file)void run(async()=>{
          const resp=await fetch(api+"/receipt",{method:"POST",body:file});const result=await resp.json();
          if(!resp.ok)throw Error(result.error?.message||"Receipt import failed.");setName(result.data.provider);
          setReceipt([result.data.price,result.data.currency,...result.data.lines].filter(Boolean).join(" · ").slice(0,600));
        });}}/>{receipt&&<label className="field">Receipt details<input maxLength={600} value={receipt} onChange={e=>setReceipt(e.target.value)}/></label>}</>:<p>AWS receipt import is unavailable. Enter the provider name above.</p>}</details>
      <p>{mode==="cloud"?"Browserbase hosts an isolated browser for this task.":"Untangle opens a new billing tab in your Chrome profile."} H receives bounded, redacted billing details. You enter sign-in details and make the final click on the provider page.</p>
      {mode===null && <div className="button-row"><Button onClick={()=>void run(async()=>{if(!await ping()){const store=process.env.NEXT_PUBLIC_UNTANGLE_EXTENSION_INSTALL_URL;if(store)window.open(store,"_blank","noopener");else throw Error("The extension is not installed. Ask your workspace administrator for the Chrome installation link.");}})}>Use the Chrome extension</Button>
        <Button disabled={!work.data?.cloud} onClick={()=>setMode("cloud")}>Continue without installing</Button>{work.data&&!work.data.cloud&&<small>Hosted browser unavailable.</small>}</div>}
      <Button variant="primary" disabled={!mode||busy||!work.data||!!(budget&&(!batch.target||Number(batch.target)<0))} onClick={()=>void run(async()=>{
        let selected=targets.filter(t=>picks.includes(t.id));if(name.trim()){const entry=await add();await work.refetch();selected=budget?[...selected,entry]:[entry];setName("");setReceipt("");}
        await start(selected);
      })}>{budget?"Check my options":"Start cancellation"}</Button></section>}
    {active.map(t=><BillingRow key={t.id} name={targets.find(x=>x.id===toolId(t))?.provider||"Provider"} task={t} running={building.slice(0,2).some(x=>x.id===t.id)||t===attention}
      attention={t===attention} background={budget} update={update}/>)}
    {(budget||active.some(t=>t.objective==="inspect"))&&active.length>0&&<section className="panel page-stack"><h2>Monthly equivalents</h2>
      <p>{cash(annual/12,batch.currency)} observed → {cash(projected,batch.currency)} projected. Target {cash(Number(batch.target)*100,batch.currency)}.</p>
      {unknown>0&&<p>{unknown} account(s) still lack a comparable {batch.currency} price. Totals cover observed amounts only.</p>}
      {projected>Number(batch.target)*100&&<p>Remaining gap {cash(projected-Number(batch.target)*100,batch.currency)} per month.</p>}
      {unresolved.length>0&&<p role="status">Choose which services provide {unresolved.join(", ")} before reviewing changes. <label className="field">Protected preferences<input value={batch.preferences} onChange={e=>edit({preferences:e.target.value,reviewQueue:[]})}/></label></p>}
      {options.map(t=><label key={t.id}><input type="checkbox" checked={approved.includes(t)} disabled={forbidden(t)||pendingConfirmation||t.prepared||t.proposal?.current.currency!==batch.currency}
        onChange={e=>edit({reviewQueue:[],included:e.target.checked?[...batch.included,t.id]:batch.included.filter(id=>id!==t.id),omitted:e.target.checked?batch.omitted.filter(id=>id!==t.id):[...batch.omitted,t.id]})}/> {t.proposal!.kind==="cancel"? "End "+t.proposal!.plan:t.proposal!.kind==="offer"?"Accept "+t.proposal!.tier:"Move "+t.proposal!.plan+" to "+t.proposal!.tier}. {t.proposal!.loss}. {t.proposal!.effective} {t.proposal!.commitment} {t.proposal!.promotion}
        {" · "}{cash(saving(t)/12,t.proposal!.current.currency)}/month. {t.proposal!.offers.join(" ")}</label>)}
      {options.length>0&&<Button variant="primary" disabled={busy||building.length>0||!approved.length||pendingConfirmation||!!unresolved.length||!!nextReview} onClick={()=>{setNotice("");edit({reviewQueue:approved.map(t=>t.id)});}}>Review selected changes</Button>}
      <p>Confirmed avoided spend forecast {cash(confirmed/12,batch.currency)}/month. Upcoming charges depend on the provider’s effective date.</p></section>}
    {active.length>0&&active.every(t=>isTerminal(t.status))&&<Button onClick={()=>{edit({ids:[],omitted:[],included:[],reviewQueue:[]});setChosen([]);}}>Choose providers</Button>}
  </div>;
}

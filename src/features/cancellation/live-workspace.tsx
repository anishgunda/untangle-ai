"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, CircleCheck, ShieldCheck, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Modal, markModalTrigger } from "@/components/ui/dialog";
import { useWorkspace } from "@/hooks/workspace";
import { isTerminal } from "@/lib/task-status";
import type { Subscription } from "@/types/domain";
import { browserMessage, liveCancellation, openTask, taskMessage, type Control, type LiveAvailability, type LiveTask } from "./local-browser";

const statusLabels = {
  created: "Ready", starting: "Connecting to H Agents", running: "Navigating provider", waiting_for_login: "Your turn",
  waiting_for_approval: "Confirmation required", paused: "Paused", verifying: "Checking confirmation",
  completed: "Verified", failed: "Could not verify", cancelled: "Stopped",
};
const reuseKey = (taskId: string) => "untangle.reuse-provider-tab." + taskId;

export function AccountCancellation({ item, requested, children }: {
  item: Subscription; requested: boolean; children: (launch: () => void) => ReactNode;
}) {
  const [showUnavailable, setShowUnavailable] = useState(requested);
  const lookup = useQuery({ queryKey: ["live-cancellation", item.id, item.website],
    queryFn: ({ signal }) => liveCancellation.current(item.id, signal), staleTime: 30_000 });
  if (lookup.isPending) return children(() => undefined);
  if (!lookup.data?.available && (!lookup.data?.task || isTerminal(lookup.data.task.status))) {
    return <>
      {children(() => { markModalTrigger(); setShowUnavailable(true); })}
      <Modal open={showUnavailable} onOpenChange={setShowUnavailable} title="Cancel with Untangle"
        description={lookup.isError ? "Untangle could not check live cancellation availability." : lookup.data?.message ?? "Live cancellation is unavailable for this subscription."}>
        <footer className="modal-footer">
          <Button onClick={() => setShowUnavailable(false)}>Go back</Button>
          {item.website && <Button asChild variant="primary">
            <a href={item.website} target="_blank" rel="noreferrer">Open provider website</a>
          </Button>}
        </footer>
      </Modal>
    </>;
  }
  if (!lookup.data) return null;
  return <LiveWorkspace key={item.id} initial={lookup.data.task} item={item} providerUrl={lookup.data.providerUrl ?? item.website} requested={requested}>{children}</LiveWorkspace>;
}

function LiveWorkspace({ item, initial, providerUrl, requested, children }: {
  item: Subscription; initial: LiveTask | null; providerUrl: string; requested: boolean; children: (launch: () => void) => ReactNode;
}) {
  const { refresh } = useWorkspace();
  const cache = useQueryClient();
  const [task, setTask] = useState(initial);
  const [dialog, setDialog] = useState(requested && item.status === "active" && (!initial || isTerminal(initial.status)));
  const [id, setId] = useState(process.env.NEXT_PUBLIC_UNTANGLE_EXTENSION_ID || "");
  const [connected, setConnected] = useState(false);
  const [consent, setConsent] = useState(false);
  const [reuseProviderTab, setReuseProviderTab] = useState(false);
  const [split, setSplit] = useState<boolean | null>(null);
  const [pending, setPending] = useState(false);
  const [held, setHeld] = useState(false);
  const [error, setError] = useState("");
  const generation = useRef(0);
  const latest = useRef(task);
  const header = useRef<HTMLHeadingElement>(null);

  const update = useCallback((value: LiveTask) => {
    latest.current = value;
    setTask(value);
    cache.setQueryData<LiveAvailability>(["live-cancellation", item.id, item.website],
      previous => previous && { ...previous, task: value });
  }, [cache, item.id, item.website]);
  const terminal = task ? isTerminal(task.status) : true;
  const active = Boolean(task && !terminal);
  const taskId = task?.id;
  const status = task?.status;

  useEffect(() => {
    const saved = localStorage.getItem("untangle.extension.id");
    if (saved && !process.env.NEXT_PUBLIC_UNTANGLE_EXTENSION_ID) setId(saved);
  }, []);

  useEffect(() => {
    let current = true;
    if (!/^[a-p]{32}$/.test(id)) return;
    void browserMessage(id, { type: "ping" }).then(() => {
      if (current) setConnected(true);
    }, () => { if (current) setConnected(false); });
    return () => { current = false; };
  }, [id]);

  useEffect(() => {
    if (active) header.current?.focus();
  }, [active]);

  useEffect(() => {
    if (!connected || held || pending || !taskId || !status || !["starting", "running", "verifying"].includes(status)) return;
    const abort = new AbortController();
    const revision = generation.current;
    let timeout = 0;
    const valid = () => !abort.signal.aborted && generation.current === revision;
    async function loop() {
      const current = latest.current;
      if (!current || !valid()) return;
      try {
        const connection = await openTask(id, current, sessionStorage.getItem(reuseKey(current.id)) === "yes");
        if (!valid()) return;
        setSplit(connection.split);
        let next = await liveCancellation.poll(current, abort.signal);
        if (!valid()) return;
        if (next.command) {
          const command = next.command;
          const observation = await taskMessage<object>(id, next, "execute", { command });
          if (!valid()) return;
          next = await liveCancellation.result(next, command, observation, abort.signal);
          if (!valid()) return;
        }
        update(next);
        if (next.status === "running" || next.status === "verifying" || next.status === "starting") {
          timeout = window.setTimeout(() => void loop(), 2000);
        } else if (isTerminal(next.status)) {
          sessionStorage.removeItem(reuseKey(next.id));
          if (next.status === "completed") await taskMessage(id, next, "close").catch(() => undefined);
          await refresh();
        }
      } catch (cause) {
        if (!valid()) return;
        setHeld(true);
        setError(cause instanceof Error ? cause.message : "Live cancellation could not continue.");
      }
    }
    timeout = window.setTimeout(() => void loop(), status === "starting" ? 0 : 2000);
    return () => { abort.abort(); window.clearTimeout(timeout); };
  }, [connected, held, id, pending, refresh, status, taskId, update]);

  async function connect(nextId = id) {
    const connection = await browserMessage<{ dynamicProviders?: boolean; reuseProviderTab?: boolean }>(nextId, { type: "ping" });
    if (!connection.dynamicProviders) throw Error("Update the Untangle Chrome extension to version 0.2.0 and reload this page.");
    localStorage.setItem("untangle.extension.id", nextId);
    setConnected(true);
    return connection;
  }

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!consent) return;
    setPending(true);
    setError("");
    try {
      const connection = await connect();
      if (reuseProviderTab && !connection.reuseProviderTab) throw Error("Reload the Untangle Chrome extension to version 0.2.1 to use an open tab.");
      const access = await browserMessage<{ permission: boolean }>(id, { type: "permission", url: providerUrl });
      if (!access.permission) {
        setError("Allow provider access in the Chrome permission window, then select Start cancellation again.");
        return;
      }
      const next = await liveCancellation.start(item.id);
      if (reuseProviderTab) sessionStorage.setItem(reuseKey(next.id), "yes");
      else sessionStorage.removeItem(reuseKey(next.id));
      update(next);
      setHeld(false);
      setDialog(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not start cancellation.");
    } finally {
      setPending(false);
    }
  }

  async function control(action: Control) {
    const current = latest.current;
    if (!current || pending) return;
    generation.current++;
    setPending(true);
    setError("");
    try {
      if (action === "stop") await taskMessage(id, current, "close").catch(() => undefined);
      if (action === "pause" || action === "take_control") await taskMessage(id, current, "suspend");
      const next = await liveCancellation.control(current, action);
      update(next);
      if (["resume", "ready", "approve"].includes(action)) await taskMessage(id, next, "resume");
      if (action === "take_control") await taskMessage(id, next, "focus");
      setHeld(false);
      if (isTerminal(next.status)) {
        sessionStorage.removeItem(reuseKey(next.id));
        await refresh();
      }
    } catch (cause) {
      setHeld(true);
      setError(cause instanceof Error ? cause.message : "The browser control failed.");
    } finally {
      setPending(false);
    }
  }

  function launch() {
    markModalTrigger();
    setError("");
    setConsent(false);
    setDialog(true);
  }

  const connection = connected ? "Chrome extension connected" : "Chrome extension disconnected";
  const message = task?.outcome === "immediate" ? "The provider confirmed cancellation. Your spending forecast has been updated."
    : task?.outcome === "scheduled" ? "The provider confirmed your membership ends at the end of its term. Renewal is off."
    : "The provider confirmed your subscription will not renew.";
  return <>
    {task && !terminal ? <section className="panel agent-panel local-cancellation" aria-label="Live cancellation">
      <div className="agent-header"><span className="soft-icon tone-violet"><Sparkles size={19} /></span>
        <div><h1 ref={header} tabIndex={-1}>Cancellation workspace</h1><p className="muted">{item.provider} · {connection}</p></div></div>
      <div className="task-status"><strong role="status">{statusLabels[task.status]}</strong>
        {split === false && <span className="muted">Your provider is open in a separate Chrome tab.</span>}</div>
      {(task.status === "waiting_for_login" || task.status === "paused") && <section className="approval-card">
        <h2>{task.status === "paused" ? "You have control" : "Continue on the provider page"}</h2>
        <p>Complete any sign-in, security check or manual step directly with the provider. Resume when you’re ready.</p>
        {task.status === "waiting_for_login" && <Button variant="primary" onClick={() => void control("ready")} disabled={pending}>I’m ready</Button>}
      </section>}
      {task.approval && <section className="approval-card"><h2><ShieldCheck size={18} /> Review cancellation</h2>
        <p>{task.approval.message}</p><p>Make the final cancellation click on the provider’s website. Then tell Untangle to check the result.</p>
        <Button variant="primary" onClick={() => void control("approve")} disabled={pending}>I confirmed on the provider site</Button>
      </section>}
      {error && <p role="alert" className="field-error">{error}</p>}
      {!connected && <label className="field">Extension ID<input value={id} onChange={event => setId(event.target.value.trim())} /></label>}
      <h2 className="timeline-title"><Activity size={17} /> Agent activity</h2>
      <ol className="agent-events" aria-live="polite">{[...task.events].reverse().map((event, index) =>
        <li key={event.at + ":" + (task.events.length - index)}><span /><div>{event.message}</div></li>)}</ol>
      <footer className="agent-actions">
        {held && <Button onClick={() => void connect().then(async () => {
          if (task.status === "running" || task.status === "verifying") await taskMessage(id, task, "resume");
          setError(""); setHeld(false);
        }).catch(cause => setError(cause.message))} disabled={pending}>Retry connection</Button>}
        {split !== null && <Button onClick={() => void taskMessage(id, task, "focus").catch(cause => setError(cause.message))} disabled={pending}>Open provider tab</Button>}
        {(task.status === "running" || task.status === "verifying") && <>
          <Button onClick={() => void control("pause")} disabled={pending}>Pause</Button>
          <Button onClick={() => void control("take_control")} disabled={pending}>Take control</Button>
        </>}
        {task.status === "paused" && <Button variant="primary" onClick={() => void control("resume")} disabled={pending}>Resume</Button>}
        <Button variant="ghost" onClick={() => void control("stop")} disabled={pending}>Stop</Button>
      </footer>
    </section> : <>
      {task?.status === "completed" && <div className="completion" role="status"><CircleCheck size={22} /><div><strong>Provider confirmation verified</strong><p>{message}</p></div></div>}
      {task?.status === "failed" && <div className="panel approval-card">
        <p role="status">Cancellation could not be verified. Check your provider before starting another task.</p>
        <Button onClick={() => void taskMessage(id, task, "close").catch(cause => setError(cause.message))}>Close provider tab</Button>
        {error && <p role="alert" className="field-error">{error}</p>}
      </div>}
      {children(launch)}
    </>}
    <Modal title="Cancel with Untangle" description="Open the real provider site in Chrome. You’ll make the final cancellation click yourself."
      open={dialog} onOpenChange={open => { if (!pending) setDialog(open); }}>
      <form onSubmit={event => void start(event)}>
        <div className="modal-body">
          <p role="status">{connection}</p>
          {!connected && <label className="field">Extension ID
            <input autoComplete="off" value={id} onChange={event => { setId(event.target.value.trim()); setConnected(false); }} required />
            <small>Load the Untangle extension from chrome://extensions and copy its ID.</small>
          </label>}
          <p className="muted">During this task the extension reads selected visible text and controls in the provider tab. Untangle shares redacted page details with H Company to guide the cancellation. Sign-in stays on the provider’s site. Some providers require you to check the final outcome yourself.</p>
          <label><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} required /> I agree to share these page details for this cancellation.</label>
          <label><input type="checkbox" checked={reuseProviderTab} onChange={event => setReuseProviderTab(event.target.checked)} /> Use my already open provider tab</label>
          {reuseProviderTab && <p className="muted">Keep the provider’s billing page open in this Chrome window. Untangle will leave that tab open when the task ends.</p>}
          <p><a className="text-link" href="/privacy" target="_blank" rel="noreferrer">Extension privacy notice</a></p>
          {error && <p className="field-error" role="alert">{error}</p>}
        </div>
        <footer className="modal-footer"><Button onClick={() => setDialog(false)} type="button" disabled={pending}>Go back</Button>
          <Button type="submit" variant="primary" disabled={pending || !consent}>{pending ? "Connecting…" : "Start cancellation"}</Button></footer>
      </form>
    </Modal>
  </>;
}

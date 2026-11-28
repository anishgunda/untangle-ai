"use client";

import { useRef, useState } from "react";
import { Activity, CircleCheck, FlaskConical, Pause, Play, RotateCcw, ShieldCheck, Sparkles } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { format } from "date-fns";
import { ProviderIcon } from "@/components/common";
import { Button } from "@/components/ui/button";
import { markModalTrigger, Modal } from "@/components/ui/dialog";
import { useWorkspace } from "@/hooks/workspace";
import { money } from "@/lib/finance";
import { taskService } from "@/services";
import { canAdvance, isTerminal } from "@/lib/task-status";
import { scenarios, type AgentTaskStatus, type CancellationTask, type Scenario, type Subscription } from "@/types/domain";
import { BrowserViewer } from "./browser-viewer";
import { AccountCancellation } from "./live-workspace";

const labels: Record<AgentTaskStatus, string> = {
  created: "Ready", starting: "Starting", running: "In progress", waiting_for_login: "Waiting for sign-in", waiting_for_approval: "Approval needed", paused: "Paused", verifying: "Verifying", completed: "Verified", failed: "Provider error", cancelled: "Ended",
};
const scenarioLabels: Record<Scenario, string> = { standard: "Standard cancellation", login: "Login required", confusing: "Confusing cancellation flow", error: "Provider error" };

interface CancellationProps {
  item: Subscription;
  requested: boolean;
  children: (launch: () => void) => React.ReactNode;
}

export function CancellationExperience(props: CancellationProps) {
  const { data } = useWorkspace();
  return data?.mode === "account" ? <AccountCancellation {...props} /> : <SimulatedCancellation {...props} />;
}

function SimulatedCancellation({ item, requested, children }: CancellationProps) {
  const { data, run, refresh, error } = useWorkspace();
  const latest = data?.tasks.find(task => task.subscriptionId === item.id);
  const [hiddenTask, setHiddenTask] = useState<string>();
  const [dismissed, setDismissed] = useState(false);
  const [choose, setChoose] = useState(false);
  const [scenario, setScenario] = useState<Scenario>("standard");
  const [busy, setBusy] = useState(false);
  const reduce = useReducedMotion();
  const nextFocus = useRef<string | null>(null);
  function focusAfterTransition() {
    if (!nextFocus.current) return;
    const target = document.getElementById(nextFocus.current);
    if (target && !target.closest("[aria-hidden=true]")) { target.focus(); nextFocus.current = null; }
  }
  const task = latest?.id !== hiddenTask ? latest : undefined;
  const approval = task?.approval;
  const approvalId = approval?.id;
  const visible = !!task && task.status !== "completed" && task.status !== "cancelled";
  const choiceOpen = choose || (requested && !dismissed && item.status === "active" && !visible);

  async function start() {
    setBusy(true);
    nextFocus.current = "cancellation-heading";
    if (await run(() => taskService.startCancellation(item.id, scenario))) {
      setHiddenTask(undefined);
      setChoose(false);
      setDismissed(true);
      window.requestAnimationFrame(focusAfterTransition);
    } else {
      nextFocus.current = null;
    }
    setBusy(false);
  }

  async function act(operation: () => Promise<CancellationTask>) {
    setBusy(true);
    const success = await run(operation);
    setBusy(false);
    return success;
  }

  async function exit() {
    if (!task) return;
    if (!isTerminal(task.status) && !(await act(() => taskService.exit(task.id)))) return;
    nextFocus.current = "launch-cancellation";
    setHiddenTask(task.id);
    setDismissed(true);
    window.requestAnimationFrame(focusAfterTransition);
  }

  function launch() {
    markModalTrigger();
    setScenario("standard");
    setChoose(true);
  }

  return <>
    <AnimatePresence initial={false} mode="wait">
      {visible && task ? <motion.div key="cancellation" className="cancellation-layout" onAnimationComplete={focusAfterTransition} initial={reduce ? false : { opacity: 0, x: 12 }} animate={{ opacity: 1, x: 0 }} exit={reduce ? { opacity: 0 } : { opacity: 0, x: 12 }} transition={{ duration: reduce ? 0 : .23 }}>
        <section className="panel agent-panel">
          <div className="agent-header"><span className="soft-icon tone-violet"><Sparkles size={19} /></span><div><h1 id="cancellation-heading" tabIndex={-1}>Cancellation workspace</h1><span className="agent-demo"><FlaskConical size={13} /> DEMO · Simulated task</span></div></div>
          <div className="agent-subscription"><ProviderIcon item={item} /><div className="list-main"><strong>{item.provider}</strong><small>{item.plan} · {money(item.amount, item.currency)} {item.cycle}</small></div></div>
          <div className="task-status"><span className="muted">Goal</span><strong>Turn off auto-renewal</strong><span className="badge badge-demo" role="status">{labels[task.status]}</span></div>
          {approval && approvalId && <section className="approval-card"><h2><ShieldCheck size={18} /> {approval.title}</h2><p>{approval.message}</p><div className="button-row"><Button variant="primary" onClick={() => void act(() => taskService.approve(task.id, approvalId))} disabled={busy}>Approve cancellation</Button><Button onClick={() => void act(() => taskService.decline(task.id, approvalId))} disabled={busy}>Keep subscription</Button></div></section>}
          {error && <p role="alert" className="field-error">The demo could not refresh its progress. Retry the connection or exit.</p>}
          <h2 className="timeline-title"><Activity size={17} /> Agent activity</h2>
          <ol className="agent-events" aria-live="polite">{[...task.events].reverse().map((event, index) => <li key={`${event.at}-${task.events.length - index}`}><span /><div>{event.message}<time dateTime={event.at}>{format(new Date(event.at), "HH:mm:ss")}</time></div></li>)}</ol>
          <footer className="agent-actions">
            {task.status === "failed" && <Button variant="primary" onClick={launch}><RotateCcw size={16} /> Retry</Button>}
            {error && <Button onClick={() => void refresh()}><RotateCcw size={16} /> Retry connection</Button>}
            {canAdvance(task.status) && !error && <Button onClick={() => void act(() => taskService.pause(task.id))} disabled={busy}><Pause size={15} /> Pause</Button>}
            {task.status === "paused" && <Button onClick={() => void act(() => taskService.resume(task.id))} disabled={busy}><Play size={15} /> Resume</Button>}
            <Button variant="ghost" onClick={() => void exit()} disabled={busy}>Exit workspace</Button>
          </footer>
        </section>
        <BrowserViewer item={item} task={task} busy={busy} onLogin={() => void act(() => taskService.simulateLogin(task.id))} />
      </motion.div> : <motion.div key="details" className="page-stack" onAnimationComplete={focusAfterTransition} initial={reduce ? false : { opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: reduce ? 0 : .24 }}>
        {task?.status === "completed" && <div className="completion" role="status"><CircleCheck size={22} /><div><strong>Simulated cancellation verified</strong><p>{item.provider} is marked cancelled in your workspace. Your active spending totals have been updated.</p></div></div>}
        {children(launch)}
      </motion.div>}
    </AnimatePresence>
    <Modal open={choiceOpen} onOpenChange={open => { if (!open && !busy) { setDismissed(true); setChoose(false); } }} title="Cancel with Untangle" description={`Simulate a cancellation for ${item.provider}. The demo uses a fictional provider account and sample screens.`}>
      <div className="modal-body"><label className="field">Demo scenario<select data-initial-focus value={scenario} onChange={event => setScenario(event.target.value as Scenario)}>{scenarios.map(value => <option key={value} value={value}>{scenarioLabels[value]}</option>)}</select></label></div>
      <footer className="modal-footer"><Button disabled={busy} onClick={() => { setDismissed(true); setChoose(false); }}>Go back</Button><Button variant="primary" disabled={busy} onClick={() => void start()}><Sparkles size={16} /> {busy ? "Starting…" : "Start simulation"}</Button></footer>
    </Modal>
  </>;
}

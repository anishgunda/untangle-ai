"use client";

import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Panel } from "@/components/common";
import { Button } from "@/components/ui/button";
import { batchKey, batchTasks, extensionId } from "@/features/cancellation/batch-runner";
import { browserMessage, type LiveTask } from "@/features/cancellation/local-browser";
import { isTerminal } from "@/lib/task-status";
import { annualCost, money } from "@/lib/finance";
import { request } from "@/services/api";

import type { Currency, Subscription } from "@/types/domain";

type Budget = { currency: Currency; targetMinor: number; preferences: string };
type Candidate = { id: string; url: string };
type Suggestion = { id: string; reason: string };

const budgetPath = "/api/v1/budget";
const statusLabel: Record<LiveTask["status"], string> = {
  created: "Queued", starting: "Starting", running: "In progress", paused: "Paused",
  waiting_for_login: "Your input needed", waiting_for_approval: "Confirmation needed",
  verifying: "Verifying", completed: "Verified", failed: "Unverified", cancelled: "Stopped",
};

export function MonthlyBudget({ currency, subscriptions }: { currency: Currency; subscriptions: Subscription[] }) {
  const cache = useQueryClient();
  const { data: setup } = useQuery({
    queryKey: ["monthly-budget"], queryFn: () => request<{ budget: Budget | null; candidates: Candidate[] }>(budgetPath),
  });
  const { data: tasks = [] } = useQuery({ queryKey: batchKey, queryFn: batchTasks.list });
  const [targetEdit, setTarget] = useState<string>();
  const [preferenceEdit, setPreferences] = useState<string>();
  const [recommendations, setRecommendations] = useState<Suggestion[]>([]);
  const [selection, setSelection] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<"plan" | "start" | "permission" | null>(null);
  const [extensionEdit, setExtension] = useState<string>();
  const [askForExtension, setAskForExtension] = useState(false);
  const enqueueAttempt = useRef<{ signature: string; id: string } | null>(null);

  const saved = setup?.budget?.currency === currency ? setup.budget : undefined;
  const target = targetEdit ?? (saved ? (saved.targetMinor / 100).toFixed(2) : "");
  const preferences = preferenceEdit ?? saved?.preferences ?? "";
  const active = subscriptions.filter(item => item.currency === currency && item.status === "active");
  const spend = active.reduce((total, item) => total + annualCost(item.amount, item.cycle), 0) / 12;
  const candidates = new Map(setup?.candidates.map(candidate => [candidate.id, candidate.url]));
  const initiated = tasks.filter(task => !isTerminal(task.status));
  const occupied = new Set(initiated.map(task => task.subscriptionId));
  const eligible = active.filter(item => candidates.has(item.id) && !occupied.has(item.id));
  const selected = eligible.filter(item => selection.includes(item.id));
  const savings = selected.reduce((total, item) => total + annualCost(item.amount, item.cycle), 0) / 12;
  const reasons = new Map(recommendations.map(item => [item.id, item.reason]));
  const gap = target !== "" ? Math.max(0, spend - Number(target)) : null;

  async function plan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setPending("plan");
    const body = { currency, targetMinor: Math.round(Number(target) * 100), preferences };
    try {
      await request<Budget>(budgetPath, "PUT", body);
      void cache.invalidateQueries({ queryKey: ["monthly-budget"] });
      const suggestions = await request<Suggestion[]>(budgetPath + "/suggestions", "POST", body);
      setRecommendations(suggestions);
      setSelection(suggestions.map(item => item.id));
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not suggest cancellations."); }
    finally { setPending(null); }
  }

  async function start() {
    if (!selected.length || pending) return;
    setError("");
    setPending("start");
    try {
      const extension = extensionEdit ?? extensionId();
      if (!/^[a-p]{32}$/.test(extension)) {
        setAskForExtension(true);
        throw Error("Enter the ID of the Untangle Chrome extension.");
      }
      const connection = await browserMessage<{ instance?: string; batchSupported?: boolean }>(extension, { type: "ping" });
      if (!connection.batchSupported || !connection.instance) throw Error("Reload Untangle Chrome extension version 0.4 or newer.");
      const permissionRequest = { type: "batchPermission", urls: selected.map(item => candidates.get(item.id)) };
      let access = await browserMessage<{ permission: boolean }>(extension, permissionRequest);
      if (!access.permission) {
        setPending("permission");
        for (let attempt = 0; attempt < 25 && !access.permission; attempt++) {
          await new Promise(resolve => window.setTimeout(resolve, 1000));
          access = await browserMessage(extension, { ...permissionRequest, checkOnly: true });
        }
        if (!access.permission) throw Error("Provider access was not granted. Try again when you are ready.");
        setPending("start");
      }
      localStorage.setItem("untangle.extension.id", extension);
      const ids = selected.map(item => item.id).sort();
      const signature = ids.join(",");
      if (enqueueAttempt.current?.signature !== signature) enqueueAttempt.current = { signature, id: crypto.randomUUID() };
      const started = await batchTasks.start(ids, { extension, instance: connection.instance }, enqueueAttempt.current.id);
      cache.setQueryData<LiveTask[]>(batchKey, previous => [
        ...(previous ?? []).filter(task => !started.some(entry => entry.subscriptionId === task.subscriptionId)), ...started,
      ]);
      setSelection([]);
      enqueueAttempt.current = null;
    } catch (cause) {
      setAskForExtension(true);
      setError(cause instanceof Error ? cause.message : "Could not queue cancellations.");
    } finally { setPending(null); }
  }

  return <Panel title="Set a monthly budget">
    <form className="agent-actions" onSubmit={event => void plan(event)}>
      <label className="field">Monthly budget ({currency})
        <input type="number" min="0" max="1000000" step=".01" required value={target} onChange={event => setTarget(event.target.value)} />
      </label>
      <label className="field">Services to keep
        <input value={preferences} onChange={event => setPreferences(event.target.value)} maxLength={600} placeholder="For example, keep Spotify" />
      </label>

      <Button variant="primary" type="submit" disabled={pending !== null}>
        {pending === "plan" ? "Finding savings…" : "Save and suggest"}
      </Button>
    </form>
    <p className="muted">Current spend {money(spend, currency)}/mo
      {gap !== null && Number.isFinite(gap) && (gap ? " · Over budget by " + money(gap, currency) : " · Within budget")}
      {selected.length > 0 && " · Selected savings " + money(savings, currency) + "/mo"}
    </p>
    <div className="panel-list">
      {initiated.map(task => {
        const item = subscriptions.find(entry => entry.id === task.subscriptionId);
        if (!item) return null;
        return <div className="list-row" key={task.id}>
          <div className="list-main"><strong>{item.provider}</strong><small>Cancellation initiated · {statusLabel[task.status]}</small></div>
          <Link href={"/subscriptions/" + item.id} className="text-link">Preview agent<span className="sr-only"> for {item.provider}</span></Link>
        </div>;
      })}
      {eligible.map(item => <label className="list-row" key={item.id}>
        <input type="checkbox" checked={selection.includes(item.id)} disabled={pending !== null}
          onChange={event => setSelection(current => event.target.checked ? [...current, item.id] : current.filter(id => id !== item.id))} />
        <span className="list-main"><strong>{item.provider}</strong>{reasons.has(item.id) && <small>{reasons.get(item.id)}</small>}</span>
        <strong className="row-amount">{money(annualCost(item.amount, item.cycle) / 12, currency)}/mo</strong>
      </label>)}
    </div>
    {selected.length > 0 && <div className="agent-actions">
      <p className="muted">Starting shares redacted provider page details with H. You confirm each cancellation yourself.</p>
      {askForExtension && <label className="field">Extension ID
        <input value={extensionEdit ?? extensionId()} onChange={event => setExtension(event.target.value.trim())} />
      </label>}
      <Button variant="primary" onClick={() => void start()} disabled={pending !== null || selected.length > 30}>
        {pending === "permission" ? "Allow access in Chrome" : pending === "start" ? "Queuing…" : "Start selected cancellations"}
      </Button>
    </div>}
    {error && <p className="field-error" role="alert">{error}</p>}
  </Panel>;
}

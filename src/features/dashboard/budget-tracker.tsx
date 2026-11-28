"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Panel } from "@/components/common";
import { Button } from "@/components/ui/button";
import { money } from "@/lib/finance";
import { request } from "@/services/api";
import type { Currency } from "@/types/domain";

type Budget = { currency: Currency; targetMinor: number; preferences: string };
type Suggestion = {
  subscriptions: { id: string; name: string; plan: string }[];
  reason: string;
  annualSavingsMinor: number;
  annualProjectedMinor: number;
};

const endpoint = "/api/v1/budget";

export function BudgetTracker({ currency, spend }: { currency: Currency; spend: number }) {
  const saved = useQuery({ queryKey: ["monthly-budget"], queryFn: () => request<Budget | null>(endpoint) });
  const budget = saved.data?.currency === currency ? saved.data : null;
  const [targetEdit, setTarget] = useState<string>();
  const [keepEdit, setKeep] = useState<string>();
  const [suggestions, setSuggestions] = useState<Suggestion[]>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const target = targetEdit ?? (budget ? (budget.targetMinor / 100).toFixed(2) : "");
  const preferences = keepEdit ?? budget?.preferences ?? "";
  const gap = target === "" ? null : Math.max(0, spend - Number(target));

  async function suggest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    setPending(true);
    setError("");
    setSuggestions(undefined);
    const body = { currency, targetMinor: Math.round(Number(target) * 100), preferences };
    try {
      await request<Budget>(endpoint, "PUT", body);
      setSuggestions(await request<Suggestion[]>(endpoint + "/suggestions", "POST", body));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not generate budget suggestions.");
    } finally { setPending(false); }
  }

  return <Panel title="Monthly budget" className="budget-tracker">
    <dl className="budget-summary">
      <div><dt>Current spend</dt><dd>{money(spend, currency)}<small>/mo</small></dd></div>
      {gap !== null && (gap > 0
        ? <div className="budget-gap"><dt>Over target</dt><dd>{money(gap, currency)}<small>/mo</small></dd></div>
        : <div className="budget-on-target"><dt>Budget status</dt><dd>Within budget</dd></div>)}
    </dl>
    <form className="budget-form" onSubmit={event => void suggest(event)}>
      <label className="field">Monthly target ({currency})
        <input type="number" min="0" max="1000000" step="0.01" required value={target} disabled={pending}
          onChange={event => { setTarget(event.target.value); setSuggestions(undefined); }} />
      </label>
      <label className="field">Services to keep <span className="muted">(optional)</span>
        <input value={preferences} maxLength={300} placeholder="e.g. Keep Spotify" disabled={pending}
          onChange={event => { setKeep(event.target.value); setSuggestions(undefined); }} />
      </label>
      <Button variant="primary" type="submit" disabled={pending || saved.isPending}>
        {pending ? "Finding options..." : "Find savings"}
      </Button>
    </form>
    {(error || saved.isError) && <p role="alert" className="field-error">{error || "Could not load the saved budget."}</p>}
    {suggestions?.length === 0 && gap !== 0 && <p role="status" className="muted">No savings options found for these preferences.</p>}
    {suggestions && suggestions.length > 0 && <>
      <h3 className="budget-options-title">Savings options</h3>
      <div className="budget-options">
        {suggestions.map(group => <article className="budget-option" key={group.subscriptions.map(item => item.id).join(",")}>
          <header>
            <h4>Save {money(group.annualSavingsMinor / 1200, currency)}<small>/mo</small></h4>
            <p className="muted">Projected spend {money(group.annualProjectedMinor / 1200, currency)}/mo</p>
          </header>
          <ul>{group.subscriptions.map(item => <li key={item.id}>
            <Link className="text-link" href={"/subscriptions/" + item.id}>{item.name}</Link> <span className="muted">{item.plan}</span>
          </li>)}</ul>
          <p className="budget-reason">{group.reason}</p>
        </article>)}
      </div>
    </>}
  </Panel>;
}

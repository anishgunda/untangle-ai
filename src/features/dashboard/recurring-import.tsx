"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { SubscriptionDialog } from "@/features/subscriptions/form";
import { money } from "@/lib/finance";
import type { Currency, Subscription, SubscriptionInput } from "@/types/domain";
import { recurringDrafts } from "./recurring-drafts";

export function RecurringImport({ currency, subscriptions }: { currency: Currency; subscriptions: Subscription[] }) {
  const [drafts, setDrafts] = useState<SubscriptionInput[]>([]);
  const [editing, setEditing] = useState<SubscriptionInput>();
  const [message, setMessage] = useState("");
  async function read(file: File | undefined) {
    if (!file) return;
    setDrafts([]);
    setMessage("");
    try {
      if (file.size > 2_000_000) throw Error("Choose a CSV smaller than 2 MB.");
      const proposed = recurringDrafts(await file.text(), currency).filter(draft => !subscriptions.some(item =>
        item.provider.toLowerCase() === draft.provider.toLowerCase() && item.currency === draft.currency && item.amount === draft.amount));
      setDrafts(proposed);
      if (!proposed.length) setMessage("No new recurring charges found.");
    } catch (cause) { setMessage(cause instanceof Error ? cause.message : "Could not read the CSV."); }
  }

  return <details className="panel">
    <summary>Import recurring charges</summary>
    <label className="field">Transaction CSV
      <input type="file" accept=".csv,text/csv" onChange={event => {
        void read(event.currentTarget.files?.[0]);
        event.currentTarget.value = "";
      }} />
    </label>
    <p className="muted">Use Date (YYYY-MM-DD), Merchant, Amount and optional Currency columns. Your file stays in this browser.</p>
    {message && <p role="status">{message}</p>}
    <div className="panel-list">{drafts.map(draft => <div className="list-row" key={JSON.stringify([draft.provider, draft.currency, draft.amount])}>
      <div className="list-main"><strong>{draft.provider}</strong><small>{money(draft.amount, draft.currency)} · {draft.cycle}</small></div>
      <Button onClick={() => setEditing(draft)}>Review draft</Button>
    </div>)}</div>
    <SubscriptionDialog open={Boolean(editing)} close={() => setEditing(undefined)} draft={editing}
      onSaved={() => setDrafts(current => current.filter(draft => draft !== editing))} />
  </details>;
}

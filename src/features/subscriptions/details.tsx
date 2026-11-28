"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ChevronLeft, Pencil, Sparkles, Trash2 } from "lucide-react";
import { format } from "date-fns";
import { ActivityRow, Empty, Panel, ProviderIcon, StatusBadge } from "@/components/common";
import { Button } from "@/components/ui/button";
import { markModalTrigger } from "@/components/ui/dialog";
import { CancellationExperience } from "@/features/cancellation/workspace";
import { useWorkspace } from "@/hooks/workspace";
import { annualCost, money, monthlyCost, upcomingDate } from "@/lib/finance";
import { DeleteSubscription } from "./controls";
import { SubscriptionDialog } from "./form";

export function Details({ id, requested }: { id: string; requested: boolean }) {
  const { data } = useWorkspace();
  const router = useRouter();
  const [edit, setEdit] = useState(false);
  const [remove, setRemove] = useState(false);
  if (!data) return null;
  const item = data.subscriptions.find(record => record.id === id);
  if (!item) return <div className="panel"><Empty title="Subscription unavailable" description="This subscription could not be found in your workspace." action={<Button asChild><Link href="/subscriptions">Back to subscriptions</Link></Button>} /></div>;
  const history = data.subscriptionActivity.filter(event => event.subscriptionId === id);
  return <div className="page-stack">
    <CancellationExperience item={item} requested={requested}>{launch => <>
      <Link href="/subscriptions" className="back-link"><ChevronLeft size={17} /> Subscriptions</Link>
      <section className="panel details-header">
        <ProviderIcon item={item} large /><div className="details-identity"><h1>{item.provider}</h1><p>{item.plan} · {item.category}</p></div><StatusBadge status={item.status} />
        <div className="button-row details-actions">
          <Button onClick={() => { markModalTrigger(); setEdit(true); }}><Pencil size={16} /> Edit</Button>
          <Button variant="ghost" aria-label="Delete subscription" onClick={() => { markModalTrigger(); setRemove(true); }}><Trash2 size={16} /></Button>
          {item.status === "active" && (item.autoRenew || data.mode === "demo") && <Button id="launch-cancellation" variant="primary" onClick={launch}><Sparkles size={17} /> Cancel with Untangle</Button>}
        </div>
      </section>
      <div className="dashboard-grid details-grid">
        <Panel title="Billing details" description="Plan cost, schedule and renewal preferences">
          <dl className="billing-details">
            <div><dt>Billing amount</dt><dd>{money(item.amount, item.currency)} · {item.currency}</dd></div><div><dt>Billing cycle</dt><dd className="capitalize">{item.cycle}</dd></div>
            <div><dt>Monthly equivalent</dt><dd>{money(monthlyCost(item.amount, item.cycle), item.currency)}</dd></div><div><dt>Annual equivalent</dt><dd>{money(annualCost(item.amount, item.cycle), item.currency)}</dd></div>
            <div><dt>Next billing date</dt><dd>{item.status === "active" ? format(upcomingDate(item), "d MMM yyyy") : "—"}</dd></div><div><dt>Auto-renew</dt><dd>{item.autoRenew ? "On" : "Off"}</dd></div>
            <div><dt>Reminder</dt><dd>{item.reminder ? `${item.reminder} ${item.reminder === "1" ? "day" : "days"} before` : "Workspace default"}</dd></div>
            <div><dt>Provider website</dt><dd>{item.website ? <a className="text-link" href={item.website} target="_blank" rel="noreferrer">Visit website</a> : "—"}</dd></div>
          </dl>
        </Panel>
        <Panel title="Notes"><p className="detail-notes">{item.notes || "No notes added."}</p></Panel>
      </div>
      <Panel title="Subscription history" description="Changes, cancellation attempts and approvals">{history.length ? <div className="panel-list">{history.map(event => <ActivityRow key={event.id} event={event} />)}</div> : <Empty kind="activity" title="No events yet" description="Future changes to this subscription will appear here." />}</Panel>
    </>}</CancellationExperience>
    <SubscriptionDialog open={edit} item={item} close={() => setEdit(false)} />
    <DeleteSubscription item={remove ? item : null} close={() => setRemove(false)} onDeleted={() => router.replace("/subscriptions")} />
  </div>;
}

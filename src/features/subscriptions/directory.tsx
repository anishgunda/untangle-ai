"use client";

import Link from "next/link";
import { useState } from "react";
import { Eye, LayoutGrid, List, Pencil, Search, Sparkles, Trash2 } from "lucide-react";
import { Empty, PageHeading, PageMotion, ProviderIcon, StatusBadge } from "@/components/common";
import { Button } from "@/components/ui/button";
import { markModalTrigger } from "@/components/ui/dialog";
import { useWorkspace } from "@/hooks/workspace";
import { annualCost, money, monthlyCost, renewals, upcomingDate } from "@/lib/finance";
import { format } from "date-fns";
import { categories, type Subscription } from "@/types/domain";
import { AddSubscription, DeleteSubscription } from "./controls";
import { SubscriptionDialog } from "./form";

function RecordActions({ item, edit, remove }: { item: Subscription; edit: () => void; remove: () => void }) {
  return <div className="record-actions">
    <Button asChild size="icon" variant="ghost"><Link href={`/subscriptions/${item.id}`} aria-label={`View ${item.provider}`} title="View details"><Eye size={16} /></Link></Button>
    <Button size="icon" variant="ghost" onClick={edit} aria-label={`Edit ${item.provider}`} title="Edit"><Pencil size={15} /></Button>
    <Button size="icon" variant="ghost" onClick={remove} aria-label={`Delete ${item.provider}`} title="Delete"><Trash2 size={15} /></Button>
    {item.status === "active" && <Button asChild size="small" variant="ghost" className="cancel-link"><Link href={`/subscriptions/${item.id}?cancel=1`} aria-label={`Cancel ${item.provider} with Untangle`} title="Cancel with Untangle"><Sparkles size={15} /><span>Cancel</span></Link></Button>}
  </div>;
}

export function Directory({ upcoming }: { upcoming: boolean }) {
  const { data } = useWorkspace();
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("");
  const [sort, setSort] = useState("renewal");
  const [view, setView] = useState<"table" | "cards">(() => typeof window !== "undefined" && window.matchMedia("(max-width: 735px)").matches ? "cards" : "table");
  const [editItem, setEdit] = useState<Subscription>();
  const [deleteItem, setDelete] = useState<Subscription | null>(null);
  if (!data) return null;
  const source = upcoming ? renewals(data.subscriptions).map(({ item }) => item) : data.subscriptions;
  const filtered = source.filter(item => `${item.provider} ${item.plan}`.toLowerCase().includes(query.trim().toLowerCase()) &&
    (!category || item.category === category) && (!status || item.status === status));
  filtered.sort((first, second) => {
    if (sort === "name") return first.provider.localeCompare(second.provider);
    if (sort === "cost") return first.currency.localeCompare(second.currency) || monthlyCost(second.amount, second.cycle) - monthlyCost(first.amount, first.cycle);
    return Number(second.status === "active") - Number(first.status === "active") || +upcomingDate(first) - +upcomingDate(second);
  });
  const actions = (item: Subscription) => <RecordActions item={item} edit={() => { markModalTrigger(); setEdit(item); }} remove={() => { markModalTrigger(); setDelete(item); }} />;
  const billing = (item: Subscription) => item.status === "active" ? format(upcomingDate(item), "d MMM yyyy") : "—";
  return <PageMotion>
    <PageHeading title={upcoming ? "Upcoming renewals" : "Subscriptions"} description={upcoming ? "Automatic renewals scheduled for the next 30 days." : "Track and manage every recurring payment in one place."}>
      <AddSubscription />
    </PageHeading>
    {upcoming && <Link className="text-link" href="/subscriptions">View all subscriptions</Link>}
    <section className="panel directory" aria-label="Subscriptions directory">
      <div className="directory-tools">
        <label className="input-with-icon"><Search size={17} /><input aria-label="Search subscriptions" placeholder="Search provider or plan…" value={query} onChange={event => setQuery(event.target.value)} /></label>
        <div className="directory-filters">
          <select aria-label="Filter by category" value={category} onChange={event => setCategory(event.target.value)}><option value="">All categories</option>{categories.map(value => <option key={value}>{value}</option>)}</select>
          <select aria-label="Filter by status" value={status} onChange={event => setStatus(event.target.value)}><option value="">All statuses</option><option value="active">Active</option><option value="cancelled">Cancelled</option></select>
          <select aria-label="Sort subscriptions" value={sort} onChange={event => setSort(event.target.value)}><option value="renewal">Renewal date</option><option value="cost">Cost by currency</option><option value="name">Provider name</option></select>
        </div>
        <div className="segmented" aria-label="Subscription view">
          <Button size="icon" variant="ghost" aria-label="Table view" aria-pressed={view === "table"} onClick={() => setView("table")}><List size={18} /></Button>
          <Button size="icon" variant="ghost" aria-label="Card view" aria-pressed={view === "cards"} onClick={() => setView("cards")}><LayoutGrid size={16} /></Button>
        </div>
      </div>
      {!filtered.length ? <Empty title={source.length ? "No matching subscriptions" : upcoming ? "No upcoming renewals" : "Add your first subscription"} description={source.length ? "Try a different search or reset your filters." : upcoming ? "Automatic payments due within 30 days will appear here." : "Add a recurring payment to see your costs and billing dates."} action={source.length ? <Button onClick={() => { setQuery(""); setCategory(""); setStatus(""); }}>Clear filters</Button> : !upcoming ? <AddSubscription /> : undefined} />
      : view === "table" ? <div className="table-scroll" tabIndex={0} role="region" aria-label="Subscription table scroll area"><table>
        <thead><tr><th>Subscription</th><th>Category</th><th>Billing price</th><th>Recurring cost</th><th>Next billing</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>{filtered.map(item => <tr key={item.id}>
          <th scope="row"><Link href={`/subscriptions/${item.id}`} className="table-provider"><ProviderIcon item={item} /><span className="list-main"><strong>{item.provider}</strong><small>{item.plan}</small></span></Link></th>
          <td>{item.category}</td><td><strong>{money(item.amount, item.currency)}</strong><small className="block capitalize">{item.cycle} · {item.currency}</small></td>
          <td><strong>{money(monthlyCost(item.amount, item.cycle), item.currency)} / mo</strong><small className="block">{money(annualCost(item.amount, item.cycle), item.currency)} / yr</small></td>
          <td>{billing(item)}</td><td><StatusBadge status={item.status} /></td><td>{actions(item)}</td>
        </tr>)}</tbody>
      </table></div> : <div className="subscription-cards">{filtered.map(item => <article className="subscription-card" key={item.id}>
        <div className="subscription-card-header"><Link href={`/subscriptions/${item.id}`} className="table-provider"><ProviderIcon item={item} /><span className="list-main"><strong>{item.provider}</strong><small>{item.plan} · {item.category}</small></span></Link><StatusBadge status={item.status} /></div>
        <dl><div><dt>Billing price</dt><dd>{money(item.amount, item.currency)} <span className="muted">/ {item.cycle} · {item.currency}</span></dd></div><div><dt>Monthly / annual</dt><dd>{money(monthlyCost(item.amount, item.cycle), item.currency)} / {money(annualCost(item.amount, item.cycle), item.currency)}</dd></div><div><dt>Next billing</dt><dd>{billing(item)}</dd></div></dl>
        {actions(item)}
      </article>)}</div>}
      <footer className="directory-footer" aria-live="polite">{filtered.length} {filtered.length === 1 ? "subscription" : "subscriptions"}</footer>
    </section>
    <SubscriptionDialog open={!!editItem} item={editItem} close={() => setEdit(undefined)} />
    <DeleteSubscription item={deleteItem} close={() => setDelete(null)} />
  </PageMotion>;
}

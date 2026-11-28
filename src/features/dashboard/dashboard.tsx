"use client";

import Link from "next/link";
import { Banknote, CalendarDays, CreditCard, Layers3, PiggyBank, Sparkles } from "lucide-react";
import { format } from "date-fns";
import { ActivityRow, Empty, PageMotion, Panel, ProviderIcon, StatusBadge } from "@/components/common";
import { useWorkspace } from "@/hooks/workspace";
import { money, monthlyCost, renewalLabel, renewals, scopedActive } from "@/lib/finance";
import { AddSubscription } from "@/features/subscriptions/controls";
import { MonthlyBudget } from "./monthly-budget";
import { RecurringImport } from "./recurring-import";
import { CategoryChart, TrendChart } from "./charts";

function HeroArtwork() {
  return <svg className="hero-art" viewBox="0 0 620 190" fill="none" aria-hidden="true">
    <defs><pattern id="hero-dots" width="15" height="15" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1" fill="#A79AF9" opacity=".28" /></pattern></defs>
    <rect x="160" width="460" height="190" fill="url(#hero-dots)" opacity=".5" />
    {Array.from({ length: 9 }, (_, index) => <path key={index} d="M-15 192C68 192 126 155 190 105C256 54 296 44 351 72C404 100 418 137 475 127C529 117 563 53 635 17" transform={`translate(0 ${index * 11 - 42})`} stroke={index === 4 ? "#9C8DF9" : "#7767F0"} strokeOpacity={index === 4 ? .69 : .36} strokeWidth="1" />)}
    <circle cx="364" cy="76" r="3" fill="#AB9EFF" /><circle cx="525" cy="111" r="3.5" fill="#AB9EFF" /><circle cx="183" cy="111" r="2.5" fill="#AB9EFF" />
  </svg>;
}

export function Dashboard() {
  const { data } = useWorkspace();
  if (!data) return null;
  const { settings, subscriptions, activities } = data;
  const { currency } = settings;
  const { yearly: total, potential, activeCount } = data.summary;
  const due = renewals(subscriptions);
  const today = new Date();
  const cards = [
    { label: "Monthly spend", value: money(total / 12, currency), caption: `Monthly equivalent · ${currency}`, Icon: CreditCard, tone: "violet" },
    { label: "Annual spend", value: money(total, currency), caption: `Estimated yearly total · ${currency}`, Icon: Banknote, tone: "sky" },
    { label: "Active subscriptions", value: activeCount, caption: `Tracked in ${currency}`, Icon: Layers3, tone: "indigo" },
    { label: "Potential savings", value: money(potential, currency), caption: "Estimated per year", Icon: PiggyBank, tone: "mint" },
  ];
  return <PageMotion>
    <header className="hero">
      <HeroArtwork />
      <div className="hero-copy"><div className="hero-date"><CalendarDays size={14} /> {format(today, "EEEE, d MMMM yyyy")}</div><h1>Good morning, {settings.name.trim().split(/\s+/)[0] || "Alex"}</h1><p>Your subscriptions, finally under control.</p></div>
      <div className="hero-action"><AddSubscription /></div>
    </header>
    {!subscriptions.length && <div className="panel"><Empty title="Add your first subscription" description="Start with a recurring payment you know. Untangle will calculate your monthly equivalent and track its next renewal." /></div>}
    <div className="metric-grid">{cards.map(({ label, value, caption, Icon, tone }) => <section className="panel metric" key={label}><div className="metric-top"><h2>{label}</h2><span className={`soft-icon tone-${tone}`}><Icon size={18} /></span></div><strong className="metric-value">{value}</strong><p>{caption}</p></section>)}</div>
    {data.mode === "account" && <>
      <MonthlyBudget key={currency} currency={currency} subscriptions={subscriptions} />
      <RecurringImport currency={currency} subscriptions={subscriptions} />
    </>}
    <div className="dashboard-grid">
      <TrendChart values={data.history} currency={currency} />
      <CategoryChart items={scopedActive(subscriptions, currency)} currency={currency} />
    </div>
    <div className="dashboard-grid">
      <Panel title="Upcoming renewals" description="Automatic renewals in the next 30 days" action={<Link className="text-link" href="/subscriptions?renewals=1">View all</Link>}>
        {due.length ? <div className="panel-list">{due.slice(0, 4).map(({ item, date }) => <Link className="list-row" key={item.id} href={`/subscriptions/${item.id}`}><ProviderIcon item={item} /><div className="list-main"><strong>{item.provider}</strong><small>{item.plan}</small></div><span className="renewal-date">{renewalLabel(date)}</span><strong className="row-amount">{money(item.amount, item.currency)}</strong></Link>)}</div> : <Empty kind="calendar" title="No upcoming renewals" description="Your next automatic payments will appear here." />}
      </Panel>
      <Panel title="Recent activity" description="Changes across your workspace" action={<Link className="text-link" href="/activity">View all</Link>}>
        {activities.length ? <div className="panel-list">{activities.slice(0, 4).map(event => <ActivityRow key={event.id} event={event} />)}</div> : <Empty kind="activity" title="No recent activity" description="Changes you make will appear here." />}
      </Panel>
    </div>
    <div className="dashboard-grid">
      <Panel title="Your subscriptions" action={<Link className="text-link" href="/subscriptions">View all</Link>}>
        {subscriptions.length ? <div className="panel-list">{subscriptions.slice(0, 4).map(item => <Link className="list-row" key={item.id} href={`/subscriptions/${item.id}`}><ProviderIcon item={item} /><div className="list-main"><strong>{item.provider}</strong><small>{item.plan}</small></div><StatusBadge status={item.status} /><strong className="row-amount">{money(monthlyCost(item.amount, item.cycle), item.currency)}<small>/mo</small></strong></Link>)}</div> : <Empty title="No subscriptions yet" description="New subscriptions will appear here." />}
      </Panel>
      <Panel title="Untangle insights" action={<span className="soft-icon tone-violet"><Sparkles size={18} /></span>} className="insight-panel">
        <div className="insight-copy"><h3>{potential ? "Review overlapping subscriptions" : "Keep an eye on recurring costs"}</h3><p>{potential ? `Review subscriptions in the same category to see whether you could save up to ${money(potential, currency)} a year.` : "Add more subscriptions to discover possible overlaps and better understand where your money goes."}</p><Link className="text-link" href="/savings">Explore savings</Link></div>
      </Panel>
    </div>
  </PageMotion>;
}

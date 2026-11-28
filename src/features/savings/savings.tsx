"use client";

import Link from "next/link";
import { BadgePercent, CircleCheck, PiggyBank } from "lucide-react";
import { Empty, PageHeading, PageMotion, Panel, ProviderIcon } from "@/components/common";
import { useWorkspace } from "@/hooks/workspace";
import { annualCost, money, opportunities, scopedActive } from "@/lib/finance";
import { CategoryChart } from "@/features/dashboard/charts";
import { Button } from "@/components/ui/button";

export function Savings() {
  const { data } = useWorkspace();
  if (!data) return null;
  const currency = data.settings.currency;
  const active = scopedActive(data.subscriptions, currency);
  const options = opportunities(active);
  const projected = options.reduce((sum, option) => sum + option.annual, 0);
  const simulated = data.simulatedAvoidedAnnualForecast;
  const guest = data.mode === "demo";
  const verified = data.verifiedAvoidedAnnualForecast ?? 0;
  const sample = options[0]?.item ?? active[0];
  return <PageMotion>
    <PageHeading title="Savings" description={`Review recurring costs and potential savings in ${currency}.`} />
    <div className="summary-grid">
      <section className="panel metric"><div className="metric-top"><h2>Estimated annual savings</h2><span className="soft-icon tone-violet"><PiggyBank size={19} /></span></div><strong className="metric-value">{money(projected, currency)}</strong><p>If you cancel the overlapping plans below</p></section>
      <section className="panel metric"><div className="metric-top"><h2>{guest ? "Simulated avoided charges" : "Verified cancellation forecast"}</h2><span className="soft-icon tone-mint"><CircleCheck size={19} /></span></div><strong className="metric-value">{money(guest ? simulated : verified, currency)}</strong><p>{guest ? "Annual forecast from verified demo cancellations." : "Projected annual charges avoided after provider confirmation."}</p></section>
    </div>
    <div className="dashboard-grid">
      <Panel title="Savings opportunities" description="Review whether you use these services enough to keep paying for them.">
        {options.length ? <div className="panel-list">{options.map(({ item, annual }) => <Link key={item.id} href={`/subscriptions/${item.id}`} className="list-row"><ProviderIcon item={item} /><div className="list-main"><strong>{item.provider}</strong><small>Overlapping {item.category.toLowerCase()} plan</small></div><strong className="row-amount savings-amount">{money(annual, currency)}<small>/yr</small></strong></Link>)}</div> : <Empty title="No overlapping plans" description="Savings opportunities will appear when you have multiple active plans in a category." action={<Button asChild><Link href="/subscriptions">Review subscriptions</Link></Button>} />}
      </Panel>
      <CategoryChart items={active} currency={currency} />
    </div>
    <Panel title="Example retention offer" description={sample ? `Compare keeping ${sample.provider} with a one-time 30% discount against cancelling.` : "Compare an example monthly plan with a one-time 30% discount against cancelling."} action={<span className="soft-icon tone-mint"><BadgePercent size={19} /></span>}>
      <div className="offer-grid"><div><strong>Keep the plan</strong><p>Save {money((sample?.amount ?? 10) * .3, currency)} on the next bill. Normal pricing resumes after that.</p></div><div><strong>Cancel the plan</strong><p>Avoid {money(sample ? annualCost(sample.amount, sample.cycle) : 120, currency)} in projected yearly charges.</p></div></div>
    </Panel>
  </PageMotion>;
}

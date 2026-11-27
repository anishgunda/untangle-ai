"use client";

import { useId } from "react";
import { Area, AreaChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Panel, Empty } from "@/components/common";
import { categoryTotals, money, monthlyCost } from "@/lib/finance";
import type { Currency, Subscription } from "@/types/domain";

export function TrendChart({ values, currency }: { values: { month: string; spend: number }[]; currency: Currency }) {
  const gradient = useId();
  return <Panel title="Spending trend" description="Monthly equivalent over time" action={<span className="range-tag">Last 6 months</span>}>
    {values.length > 0 ? <div className="trend-chart" role="img" aria-label={`Estimated monthly equivalent: ${values.map(point => `${point.month} ${money(point.spend, currency)}`).join(", ")}`}>
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <AreaChart data={values} margin={{ top: 12, right: 12, left: 0, bottom: 1 }}>
          <defs><linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#7566F5" stopOpacity={0.22} /><stop offset="100%" stopColor="#7566F5" stopOpacity={0.02} /></linearGradient></defs>
          <CartesianGrid stroke="var(--line)" vertical={false} strokeDasharray="4 4" />
          <XAxis dataKey="month" tickLine={false} axisLine={false} tick={{ fill: "var(--muted)", fontSize: 12 }} dy={8} />
          <YAxis width={49} tickCount={5} domain={[0, "auto"]} tickLine={false} axisLine={false} tick={{ fill: "var(--muted)", fontSize: 12 }} tickFormatter={value => money(value, currency, 0)} />
          <Tooltip formatter={(value: number) => [money(value, currency), "Monthly equivalent"]} contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 9, color: "var(--ink)" }} />
          <Area type="monotone" dataKey="spend" stroke="#7566F5" strokeWidth={2.5} fill={`url(#${gradient})`} isAnimationActive={false} dot={{ r: 3.1, stroke: "#7566F5", strokeWidth: 2, fill: "var(--surface)" }} activeDot={{ r: 5 }} />
        </AreaChart>
      </ResponsiveContainer>
    </div> : <Empty title="No spending to chart" description={`Add a subscription in ${currency} to start tracking spending.`} />}
  </Panel>;
}

export function CategoryChart({ items, currency }: { items: Subscription[]; currency: Currency }) {
  const values = categoryTotals(items);
  const total = items.reduce((sum, item) => sum + monthlyCost(item.amount, item.cycle), 0);
  return <Panel title="Spending by category" description="Where your subscriptions go">
    {values.length ? <div className="category-chart">
      <div className="donut" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%" minWidth={0}>
          <PieChart><Pie data={values} dataKey="amount" innerRadius="71%" outerRadius="96%" paddingAngle={values.length > 1 ? 4 : 0} cornerRadius={5} stroke="none" isAnimationActive={false}>
            {values.map(item => <Cell key={item.name} fill={item.color} />)}
          </Pie></PieChart>
        </ResponsiveContainer>
        <div className="donut-center"><strong>{money(total, currency)}</strong><small>per month</small></div>
      </div>
      <ul className="chart-legend">{values.map(item => <li key={item.name}><span className="legend-mark" style={{ backgroundColor: item.color }} /><span>{item.name}</span><strong>{money(item.amount, currency)}</strong></li>)}</ul>
    </div> : <Empty title="No category spending" description={`Your active ${currency} subscriptions will appear here.`} />}
  </Panel>;
}

import { addDays, addMonths, addWeeks, addYears, differenceInCalendarDays, differenceInCalendarMonths, differenceInCalendarYears, format, parseISO, startOfDay } from "date-fns";
import { categories, type BillingCycle, type Currency, type Subscription } from "@/types/domain";

const occurrences: Record<BillingCycle, number> = { weekly: 52, monthly: 12, quarterly: 4, yearly: 1 };

export function annualCost(amount: number, cycle: BillingCycle) {
  return amount * occurrences[cycle];
}

export function monthlyCost(amount: number, cycle: BillingCycle) {
  return annualCost(amount, cycle) / 12;
}

export function money(amount: number, currency: Currency, precision = 2) {
  return new Intl.NumberFormat("en-GB", { style: "currency", currency, minimumFractionDigits: precision, maximumFractionDigits: precision }).format(amount);
}

export function scopedActive(items: Subscription[], currency: Currency) {
  return items.filter(item => item.currency === currency && item.status === "active");
}

export function dateLabel(date: string, pattern = "d MMM yyyy") {
  return format(parseISO(date), pattern);
}

export function upcomingDate(item: Subscription, today = new Date()) {
  const billing = parseISO(item.nextBilling);
  const current = startOfDay(today);
  if (!item.autoRenew || billing >= current) return billing;
  switch (item.cycle) {
    case "weekly": return addWeeks(billing, Math.ceil(differenceInCalendarDays(current, billing) / 7));
    case "yearly": {
      const count = differenceInCalendarYears(current, billing);
      const billingThisYear = addYears(billing, count);
      return billingThisYear < current ? addYears(billing, count + 1) : billingThisYear;
    }
    default: {
      const step = item.cycle === "quarterly" ? 3 : 1;
      const offset = Math.floor(differenceInCalendarMonths(current, billing) / step) * step;
      const candidate = addMonths(billing, offset);
      return candidate < current ? addMonths(billing, offset + step) : candidate;
    }
  }
}

export function renewalLabel(date: Date, today = new Date()) {
  const days = differenceInCalendarDays(date, today);
  if (days === 0) return "Today";
  if (days === 1) return "Tomorrow";
  return format(date, "d MMM");
}

export function renewals(items: Subscription[], today = new Date()) {
  return items.filter(item => item.status === "active" && item.autoRenew)
    .map(item => ({ item, date: upcomingDate(item, today) }))
    .filter(({ date }) => date <= addDays(today, 30))
    .sort((first, second) => +first.date - +second.date);
}

export const categoryColors = ["#7566f5", "#a79af9", "#55c6ab", "#7187ea", "#e4a765"];

export function categoryTotals(items: Subscription[]) {
  return categories.map((name, index) => ({
    name,
    color: categoryColors[index],
    amount: items.filter(item => item.category === name).reduce((sum, item) => sum + monthlyCost(item.amount, item.cycle), 0),
  })).filter(item => item.amount > 0).sort((first, second) => second.amount - first.amount);
}

// The demo estimates the effect of reviewing overlapping subscriptions.
export function opportunities(items: Subscription[]) {
  return categories.flatMap(category => {
    const group = items.filter(item => item.category === category).sort((first, second) => monthlyCost(second.amount, second.cycle) - monthlyCost(first.amount, first.cycle));
    return group.slice(1).map(item => ({ item, annual: annualCost(item.amount, item.cycle) }));
  });
}

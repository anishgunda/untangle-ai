import { addMonths, addWeeks, formatISO, parseISO } from "date-fns";
import { currencies, type BillingCycle, type Currency, type SubscriptionInput } from "@/types/domain";

function parseCsv(source: string) {
  const rows: string[][] = [];
  let row: string[] = [];
  let value = "";
  let quoted = false;
  for (let index = 0; index < source.length; index++) {
    const char = source[index];
    if (char === '"') {
      if (quoted && source[index + 1] === '"') { value += '"'; index++; }
      else quoted = !quoted;
    } else if (!quoted && (char === "," || char === "\n")) {
      row.push(value.trim());
      value = "";
      if (char === "\n") { rows.push(row); row = []; }
    } else if (char !== "\r") value += char;
  }
  if (quoted) throw Error("Check the CSV for an unclosed quote.");
  if (row.length || value) rows.push([...row, value.trim()]);
  return rows;
}

const patterns: { cycle: BillingCycle; days: number; tolerance: number; count: number; months?: number }[] = [
  { cycle: "weekly", days: 7, tolerance: 1, count: 3 },
  { cycle: "monthly", days: 30, tolerance: 4, count: 3, months: 1 },
  { cycle: "quarterly", days: 91, tolerance: 6, count: 3, months: 3 },
  { cycle: "yearly", days: 365, tolerance: 7, count: 2, months: 12 },
];

export function recurringDrafts(csv: string, defaultCurrency: Currency): SubscriptionInput[] {
  const [header = [], ...rows] = parseCsv(csv.replace(/^\uFEFF/, ""));
  const column = (...names: string[]) => header.findIndex(name => names.includes(name.toLowerCase()));
  const columns = { date: column("date"), merchant: column("merchant", "description"), amount: column("amount"), currency: column("currency") };
  if ([columns.date, columns.merchant, columns.amount].some(index => index < 0)) {
    throw Error("Use a CSV with Date, Merchant or Description, and Amount columns.");
  }
  const groups = new Map<string, { provider: string; amount: number; currency: Currency; dates: Set<number> }>();
  for (const row of rows) {
    const dateText = row[columns.date] ?? "";
    const provider = row[columns.merchant];
    const date = Date.parse(dateText + "T00:00:00Z");
    const currency = (row[columns.currency] || defaultCurrency).toUpperCase() as Currency;
    const rawAmount = row[columns.amount] ?? "";
    const amount = Math.abs(Number(rawAmount.replace(/^[£$€]/, "")));
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dateText) || !Number.isFinite(date) ||
        new Date(date).toISOString().slice(0, 10) !== dateText || !provider ||
        !currencies.includes(currency) || !/^[£$€]?-?\d+(?:\.\d{1,2})?$/.test(rawAmount) ||
        amount <= 0 || amount > 1_000_000) continue;
    const key = JSON.stringify([provider.toLowerCase(), currency, amount]);
    const group = groups.get(key) ?? { provider, currency, amount, dates: new Set<number>() };
    group.dates.add(date);
    groups.set(key, group);
  }

  const drafts: SubscriptionInput[] = [];
  for (const { provider, currency, amount, dates } of groups.values()) {
    const ordered = [...dates].sort((a, b) => a - b);
    const pattern = patterns.find(({ count, days, tolerance }) => ordered.length >= count &&
      ordered.slice(-(count - 1)).every((date, index) =>
        Math.abs((date - ordered[ordered.length - count + index]) / 86_400_000 - days) <= tolerance));
    if (!pattern) continue;
    const latest = parseISO(new Date(ordered.at(-1)!).toISOString().slice(0, 10));
    const next = pattern.months ? addMonths(latest, pattern.months) : addWeeks(latest, 1);
    drafts.push({
      provider: provider.slice(0, 80), plan: "Imported recurring payment", cycle: pattern.cycle, amount, currency,
      nextBilling: formatISO(next, { representation: "date" }), autoRenew: true,
      website: "", category: "Other", reminder: "", notes: "", icon: "box", color: "violet",
    });
  }
  return drafts;
}

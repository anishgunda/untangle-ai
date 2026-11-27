import { describe, expect, it } from "vitest";
import { annualCost, categoryTotals, monthlyCost, renewals, scopedActive, upcomingDate } from "./finance";
import type { BillingCycle, Subscription } from "@/types/domain";

const base: Subscription = {
  id: "test-plan", provider: "Test provider", plan: "Basic", website: "", category: "Entertainment",
  amount: 10, currency: "GBP", cycle: "monthly", nextBilling: "2024-01-31", reminder: "", notes: "",
  autoRenew: true, icon: "play", color: "violet", status: "active",
  createdAt: "2024-01-01T00:00:00Z", updatedAt: "2024-01-01T00:00:00Z",
};

describe("recurring costs", () => {
  it.each([["weekly", 520], ["monthly", 120], ["quarterly", 40], ["yearly", 10]] satisfies [BillingCycle, number][])(
    "normalises %s bills to the annual and monthly equivalent", (cycle, annual) => {
      expect(annualCost(10, cycle)).toBe(annual);
      expect(monthlyCost(10, cycle)).toBeCloseTo(annual / 12);
    },
  );

  it("keeps different currencies and cancelled plans out of the active total", () => {
    const records: Subscription[] = [
      { ...base, amount: 60, cycle: "yearly" },
      { ...base, id: "usd", currency: "USD", amount: 999 },
      { ...base, id: "cancelled", status: "cancelled", amount: 400 },
    ];
    expect(categoryTotals(scopedActive(records, "GBP"))).toEqual([
      { name: "Entertainment", amount: 5, color: "#7566f5" },
    ]);
  });

  it("uses the original billing day after a short month and skips non-renewing plans", () => {
    const record = { ...base, nextBilling: "2024-01-31" };
    const today = new Date(2024, 2, 1);
    expect(upcomingDate(record, today)).toEqual(new Date(2024, 2, 31));
    expect(renewals([record, { ...record, autoRenew: false }, { ...record, status: "cancelled" }], today)).toHaveLength(1);
  });
});

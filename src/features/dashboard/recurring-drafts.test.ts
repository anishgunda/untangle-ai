import { describe, expect, it } from "vitest";
import { recurringDrafts } from "./recurring-drafts";

describe("transaction drafts", () => {
  it("suggests repeat payments and ignores isolated charges", () => {
    const csv = [
      "Date,Merchant,Amount,Currency",
      '2026-01-15,"Music, Inc.",-9.99,GBP',
      '2026-02-15,"Music, Inc.",-9.99,GBP',
      '2026-03-15,"Music, Inc.",-9.99,GBP',
      "2026-03-01,One-off,-7.00,GBP",
      "2026-02-30,Invalid,-20.00,GBP",
    ].join("\r\n");
    expect(recurringDrafts(csv, "USD")).toMatchObject([
      { provider: "Music, Inc.", amount: 9.99, currency: "GBP", cycle: "monthly", nextBilling: "2026-04-15" },
    ]);
  });
});

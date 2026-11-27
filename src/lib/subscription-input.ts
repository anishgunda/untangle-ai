import { z } from "zod";
import { categories, colors, currencies, cycles, icons } from "@/types/domain";

export const reminder = z.enum(["", "1", "3", "7", "14"]);
export const website = z.string().trim().max(300).refine(value => {
  if (!value) return true;
  try {
    const url = new URL(value);
    return /^https?:\/\//i.test(value) && ["https:", "http:"].includes(url.protocol)
      && !url.username && !url.password && !url.search && !url.hash;
  } catch { return false; }
}, "Enter an HTTP or HTTPS website URL without credentials, query parameters or fragments.");

export const subscriptionSchema = z.object({
  provider: z.string().trim().min(1, "Enter a provider name.").max(80),
  plan: z.string().trim().min(1, "Enter a plan name.").max(80),
  website,
  category: z.enum(categories),
  amount: z.number().finite().min(.01).max(1000000).refine(value => Math.abs(Math.round(value * 100) / 100 - value) < 1e-9, "Use up to two decimal places."),
  currency: z.enum(currencies),
  cycle: z.enum(cycles),
  nextBilling: z.string().date().refine(value => value >= "1900-01-01" && value <= "9999-12-31", "Enter a year from 1900 to 9999."),
  reminder,
  notes: z.string().trim().max(1500),
  autoRenew: z.boolean(),
  icon: z.enum(icons),
  color: z.enum(colors),
}).strict();

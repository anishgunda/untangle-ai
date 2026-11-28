"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { format } from "date-fns";
import { useForm } from "react-hook-form";
import { subscriptionSchema } from "@/lib/subscription-input";
import { ProviderIcon } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { useWorkspace } from "@/hooks/workspace";
import { subscriptionService } from "@/services";
import { categories, colors, currencies, cycles, icons, type Currency, type Subscription, type SubscriptionInput } from "@/types/domain";

function SubscriptionForm({ item, draft, currency, close, onSaved }: {
  item?: Subscription; draft?: SubscriptionInput; currency: Currency; close: () => void; onSaved?: () => void;
}) {
  const { run } = useWorkspace();
  const initial: SubscriptionInput = item ?? draft ?? {
    provider: "", plan: "", website: "", category: "Entertainment", amount: Number.NaN, currency, cycle: "monthly", nextBilling: format(new Date(), "yyyy-MM-dd"), reminder: "", notes: "", autoRenew: true, icon: "box", color: "violet",
  };
  const { register, handleSubmit, watch, setValue, formState: { errors, isSubmitting } } = useForm<SubscriptionInput>({
    resolver: zodResolver(subscriptionSchema.strip()), defaultValues: initial,
  });
  const icon = watch("icon");
  const color = watch("color");
  const submit = handleSubmit(async values => {
    const saved = await run(() => item ? subscriptionService.update(item.id, values) : subscriptionService.create(values), item ? "Subscription updated" : "Subscription added");
    if (saved) { onSaved?.(); close(); }
  });
  return <form onSubmit={submit} className="subscription-form" noValidate>
    <div className="modal-body form-grid">
      <label>Provider name<input data-initial-focus placeholder="e.g. Streamline" {...register("provider")} aria-invalid={!!errors.provider} />{errors.provider && <span className="field-error">{errors.provider.message}</span>}</label>
      <label>Plan name<input placeholder="e.g. Premium" {...register("plan")} aria-invalid={!!errors.plan} />{errors.plan && <span className="field-error">{errors.plan.message}</span>}</label>
      <label className="full-field">Website URL <span className="optional">Optional</span><input type="url" placeholder="https://example.com" {...register("website")} aria-invalid={!!errors.website} />{errors.website && <span className="field-error">{errors.website.message}</span>}</label>
      <label>Category<select {...register("category")}>{categories.map(value => <option key={value}>{value}</option>)}</select></label>
      <label>Billing cycle<select {...register("cycle")} className="capitalize">{cycles.map(value => <option key={value} value={value}>{value[0].toUpperCase() + value.slice(1)}</option>)}</select></label>
      <label>Amount<input type="number" inputMode="decimal" step="0.01" min="0.01" placeholder="0.00" {...register("amount", { valueAsNumber: true })} aria-invalid={!!errors.amount} />{errors.amount && <span className="field-error">{errors.amount.message}</span>}</label>
      <label>Currency<select {...register("currency")}>{currencies.map(value => <option key={value}>{value}</option>)}</select></label>
      <label>Next billing date<input type="date" {...register("nextBilling")} aria-invalid={!!errors.nextBilling} />{errors.nextBilling && <span className="field-error">{errors.nextBilling.message}</span>}</label>
      <label>Reminder<select {...register("reminder")}><option value="">Workspace default</option>{[1, 3, 7, 14].map(days => <option key={days} value={days}>{days} {days === 1 ? "day" : "days"} before</option>)}</select></label>
      <label className="full-field">Notes <span className="optional">Optional</span><textarea rows={2} placeholder="Anything you want to remember about this subscription" {...register("notes")} aria-invalid={!!errors.notes} />{errors.notes && <span className="field-error">{errors.notes.message}</span>}</label>
      <fieldset className="full-field chooser"><legend>Provider icon</legend>{icons.map(value => <button type="button" key={value} aria-label={`${value} icon`} aria-pressed={icon === value} onClick={() => setValue("icon", value)}><ProviderIcon item={{ icon: value, color }} /></button>)}</fieldset>
      <fieldset className="full-field chooser"><legend>Icon colour</legend>{colors.map(value => <button className={`swatch tone-${value}`} type="button" key={value} aria-label={`${value} colour`} aria-pressed={color === value} onClick={() => setValue("color", value)}><span /></button>)}</fieldset>
      {item?.status !== "cancelled" && <label className="toggle-row full-field"><span><strong>Auto-renew</strong><small>Include this subscription in upcoming renewals.</small></span><input type="checkbox" className="switch" {...register("autoRenew")} /></label>}
    </div>
    <footer className="modal-footer"><Button onClick={close}>Cancel</Button><Button type="submit" variant="primary" disabled={isSubmitting}>{isSubmitting ? "Saving…" : item ? "Save changes" : "Add subscription"}</Button></footer>
  </form>;
}

export function SubscriptionDialog({ open, close, item, draft, onSaved }: {
  open: boolean; close: () => void; item?: Subscription; draft?: SubscriptionInput; onSaved?: () => void;
}) {
  const { data } = useWorkspace();
  return <Modal open={open} onOpenChange={value => { if (!value) close(); }} title={item ? "Edit subscription" : "Add subscription"} description={item ? `Update your ${item.provider} plan.` : "Enter the details of a recurring payment you want to track."} wide>
    {open && <SubscriptionForm key={item?.id ?? "new"} item={item} draft={draft} onSaved={onSaved} currency={data?.settings.currency ?? "GBP"} close={close} />}
  </Modal>;
}

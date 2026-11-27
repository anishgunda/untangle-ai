"use client";

import { useState } from "react";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { markModalTrigger, Modal } from "@/components/ui/dialog";
import { useWorkspace } from "@/hooks/workspace";
import { subscriptionService } from "@/services";
import type { Subscription } from "@/types/domain";
import { SubscriptionDialog } from "./form";

export function AddSubscription() {
  const [open, setOpen] = useState(false);
  return <><Button variant="primary" onClick={() => { markModalTrigger(); setOpen(true); }}><Plus size={17} /> Add subscription</Button>
    <SubscriptionDialog open={open} close={() => setOpen(false)} /></>;
}

export function DeleteSubscription({ item, close, onDeleted }: { item: Subscription | null; close: () => void; onDeleted?: () => void }) {
  const [busy, setBusy] = useState(false);
  const { run } = useWorkspace();
  async function remove() {
    if (!item) return;
    setBusy(true);
    const deleted = await run(() => subscriptionService.remove(item.id), "Subscription deleted");
    setBusy(false);
    if (deleted) { close(); onDeleted?.(); }
  }
  return <Modal open={!!item} onOpenChange={open => { if (!open && !busy) close(); }} title="Delete subscription?" description={`${item?.provider ?? "This subscription"} will be removed from your workspace. This action cannot be undone.`}>
    <footer className="modal-footer"><Button data-initial-focus onClick={close} disabled={busy}>Keep subscription</Button><Button variant="danger" onClick={() => void remove()} disabled={busy}>{busy ? "Deleting…" : "Delete subscription"}</Button></footer>
  </Modal>;
}

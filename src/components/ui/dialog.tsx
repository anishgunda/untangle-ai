"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { useRef, type ReactNode } from "react";
import { Button } from "./button";

export function Modal({ open, onOpenChange, title, description, children, wide, side }: {
  open: boolean; onOpenChange: (open: boolean) => void; title: string; description: string; children: ReactNode; wide?: boolean; side?: boolean;
}) {
  const content = useRef<HTMLDivElement>(null);
  return <Dialog.Root open={open} onOpenChange={onOpenChange}>
    <Dialog.Portal>
      <Dialog.Overlay className="modal-overlay" />
      <Dialog.Content ref={content} className={`modal ${wide ? "modal-wide" : ""} ${side ? "modal-side" : ""}`}
        onOpenAutoFocus={event => {
          const target = content.current?.querySelector<HTMLElement>("[data-initial-focus]");
          if (target) { event.preventDefault(); target.focus(); }
        }}
        onCloseAutoFocus={event => {
          const target = document.querySelector<HTMLElement>("[data-modal-trigger]");
          if (target) {
            event.preventDefault();
            target.removeAttribute("data-modal-trigger");
            target.focus();
          }
        }}>
        <header className="modal-header">
          <div><Dialog.Title>{title}</Dialog.Title><Dialog.Description>{description}</Dialog.Description></div>
          <Dialog.Close asChild><Button size="icon" variant="ghost" aria-label="Close dialog"><X size={18} /></Button></Dialog.Close>
        </header>
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}

export function markModalTrigger() {
  if (document.activeElement instanceof HTMLElement) document.activeElement.dataset.modalTrigger = "";
}

"use client";

import { useEffect, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import type { Subscription } from "@/types/domain";

export function AccountCancellation({ item, requested, children }: {
  item: Subscription; requested: boolean; children: (launch: () => void) => ReactNode;
}) {
  const router = useRouter();
  const url = "/billing-work?subscription=" + encodeURIComponent(item.id);
  useEffect(() => { if (requested) router.replace(url); }, [requested, router, url]);
  return children(() => router.push(url));
}

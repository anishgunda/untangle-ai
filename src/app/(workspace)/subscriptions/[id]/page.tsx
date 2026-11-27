import type { Metadata } from "next";
import { WorkspaceGate } from "@/components/common";
import { Details } from "@/features/subscriptions/details";

export const metadata: Metadata = { title: "Subscription details" };
export default async function Page({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<{ cancel?: string }> }) {
  const [{ id }, { cancel }] = await Promise.all([params, searchParams]);
  return <WorkspaceGate><Details key={id} id={id} requested={cancel === "1"} /></WorkspaceGate>;
}

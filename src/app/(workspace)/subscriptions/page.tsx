import type { Metadata } from "next";
import { WorkspaceGate } from "@/components/common";
import { Directory } from "@/features/subscriptions/directory";

export const metadata: Metadata = { title: "Subscriptions" };
export default async function Page({ searchParams }: { searchParams: Promise<{ renewals?: string }> }) {
  const { renewals } = await searchParams;
  return <WorkspaceGate><Directory upcoming={renewals === "1"} /></WorkspaceGate>;
}

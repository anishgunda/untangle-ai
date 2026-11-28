import { WorkspaceGate } from "@/components/common";
import { BillingWork } from "@/features/cancellation/billing-work";

export default async function Page({searchParams}: {searchParams: Promise<{mode?: string; subscription?: string}>}) {
  const params = await searchParams;
  return <WorkspaceGate><BillingWork budget={params.mode === "budget"} initial={params.subscription} /></WorkspaceGate>;
}

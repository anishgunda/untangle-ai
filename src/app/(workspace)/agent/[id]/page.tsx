import { notFound, redirect } from "next/navigation";
import { workspaceSignInPath } from "@/lib/auth-config";
import { readTask } from "@/services/server-api";

export default async function AgentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(id)) notFound();
  const task = await readTask(id);
  if (!task.ok) {
    if (task.status === 401) redirect(workspaceSignInPath(`/agent/${id}`));
    notFound();
  }
  redirect(`/subscriptions/${task.data.subscriptionId}`);
}

import Link from "next/link";
import { redirect } from "next/navigation";
import { Shell } from "@/components/shell";
import { workspaceSignInPath } from "@/lib/auth-config";
import { readProfile } from "@/services/server-api";

export const dynamic = "force-dynamic";

export default async function WorkspaceLayout({ children }: { children: React.ReactNode }) {
  const profile = await readProfile();
  if (!profile.ok) {
    if (profile.status === 401) redirect(workspaceSignInPath());
    return <main className="auth-shell"><section className="panel auth-fallback">
      <h1>Workspace unavailable</h1><p>Try again in a moment.</p><Link className="text-link" href="/sign-in">Return to sign in</Link>
    </section></main>;
  }
  return <Shell key={profile.data.workspaceId} mode={profile.data.mode}>{children}</Shell>;
}

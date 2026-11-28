import { SignIn, SignOutButton, SignUp } from "@clerk/nextjs";
import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";
import Link from "next/link";
import { BrandMark } from "@/components/common";
import { Button } from "@/components/ui/button";
import { clerkEnabled, intendedPath } from "@/lib/auth-config";
import { DemoStart } from "./demo-start";

export async function AuthPage({ action, next, demoError, workspaceError }: {
  action: "sign-in" | "sign-up"; next?: string; demoError?: string; workspaceError?: boolean;
}) {
  const destination = intendedPath(next);
  if (clerkEnabled && (await auth()).userId) {
    if (!workspaceError) redirect(destination);
    return <main className="auth-shell"><section className="panel auth-fallback" aria-labelledby="workspace-access-title">
      <h1 id="workspace-access-title">Workspace access unavailable</h1>
      <p>You’re signed in, but the Untangle API rejected this session. Retry the workspace or sign out and sign in again.</p>
      <div className="button-row">
        <Button asChild variant="primary"><Link href={destination} prefetch={false}>Retry workspace</Link></Button>
        <SignOutButton><Button>Sign out</Button></SignOutButton>
      </div>
    </section></main>;
  }
  const signIn = action === "sign-in";
  const alternate = signIn ? "/sign-up" : "/sign-in";
  const alternateUrl = next ? `${alternate}?redirect_url=${encodeURIComponent(destination)}` : alternate;
  const appearance = { variables: { colorPrimary: "#6957df", borderRadius: "0.65rem", fontFamily: "Geist Variable, system-ui, sans-serif" } };
  return <main className="auth-shell">
    <Link href="/" className="brand auth-brand"><BrandMark /><span>Untangle <b>AI</b></span></Link>
    <section className="auth-content">
      <header><h1>{signIn ? "Welcome to Untangle AI" : "Create your Untangle AI account"}</h1><p>Your subscriptions, finally under control.</p></header>
      {clerkEnabled ? signIn
        ? <SignIn path="/sign-in" routing="path" signUpUrl={alternateUrl} forceRedirectUrl={destination} appearance={appearance} />
        : <SignUp path="/sign-up" routing="path" signInUrl={alternateUrl} forceRedirectUrl={destination} appearance={appearance} />
        : <div className="panel auth-fallback"><h2>{signIn ? "Account sign-in is unavailable" : "Account registration is unavailable"}</h2><p>Try the interactive demo while account access is being configured.</p></div>}
      {signIn ? <div className="panel auth-demo" id="interactive-demo"><div><strong>Explore with sample data</strong><p>Try subscription tracking and simulated cancellations in an isolated workspace.</p></div><DemoStart error={demoError} /></div>
        : <Link href={alternateUrl} className="text-link">Back to sign in</Link>}
    </section>
  </main>;
}

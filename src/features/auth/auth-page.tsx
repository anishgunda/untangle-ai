import { SignIn, SignUp } from "@clerk/nextjs";
import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";
import Link from "next/link";
import { BrandMark } from "@/components/common";
import { clerkEnabled, intendedPath } from "@/lib/auth-config";
import { DemoStart } from "./demo-start";

export async function AuthPage({ action, next, demoError }: { action: "sign-in" | "sign-up"; next?: string; demoError?: string }) {
  const destination = intendedPath(next);
  if (clerkEnabled && (await auth()).userId) redirect(destination);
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

import { ClerkProvider } from "@clerk/nextjs";
import type { Metadata } from "next";
import "@fontsource-variable/geist";
import "./globals.css";
import "./workspace.css";
import "./responsive.css";
import "./auth.css";
import { clerkEnabled } from "@/lib/auth-config";

export const metadata: Metadata = {
  title: { default: "Untangle AI", template: "%s | Untangle AI" },
  description: "Your subscriptions, finally under control.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const content = <html lang="en" suppressHydrationWarning><body>{children}</body></html>;
  return clerkEnabled ? <ClerkProvider signInUrl="/sign-in" signUpUrl="/sign-up"
    signInFallbackRedirectUrl="/dashboard" signUpFallbackRedirectUrl="/dashboard" afterSignOutUrl="/sign-in">
    {content}
  </ClerkProvider> : content;
}

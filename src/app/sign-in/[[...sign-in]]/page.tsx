import type { Metadata } from "next";
import { AuthPage } from "@/features/auth/auth-page";

export const metadata: Metadata = { title: "Sign in" };

export default async function Page({ searchParams }: { searchParams: Promise<{ redirect_url?: string; demo_error?: string; workspace_error?: string }> }) {
  const query = await searchParams;
  return <AuthPage action="sign-in" next={query.redirect_url} demoError={query.demo_error} workspaceError={query.workspace_error === "1"} />;
}

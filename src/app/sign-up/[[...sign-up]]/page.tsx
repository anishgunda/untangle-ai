import type { Metadata } from "next";
import { AuthPage } from "@/features/auth/auth-page";

export const metadata: Metadata = { title: "Create an account" };

export default async function Page({ searchParams }: { searchParams: Promise<{ redirect_url?: string }> }) {
  return <AuthPage action="sign-up" next={(await searchParams).redirect_url} />;
}

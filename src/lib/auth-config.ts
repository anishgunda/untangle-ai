export const clerkEnabled = Boolean(process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY && process.env.CLERK_SECRET_KEY);

export function intendedPath(value: string | null | undefined) {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//") || /[\\\x00-\x1f]/.test(value)) return "/dashboard";
  const pathname = value.split(/[?#]/, 1)[0];
  return /^\/(dashboard|subscriptions|savings|activity|settings|billing-work|agent)(?:\/|$)/.test(pathname) ? value : "/dashboard";
}

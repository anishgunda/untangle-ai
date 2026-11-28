import { clerkMiddleware } from "@clerk/nextjs/server";
import { NextResponse, type NextRequest } from "next/server";
import { clerkEnabled, intendedPath } from "@/lib/auth-config";
import { demoCookieName } from "@/lib/demo-cookie";

const protectedPage = /^\/(dashboard|subscriptions|savings|activity|settings|billing-work|agent)(?:\/|$)/;

async function gate(request: NextRequest, signedIn: boolean) {
  if (signedIn || !protectedPage.test(request.nextUrl.pathname)) return NextResponse.next();
  // The workspace layout asks FastAPI to validate the guest session before rendering data.
  if (request.cookies.has(demoCookieName)) return NextResponse.next();
  const signIn = new URL("/sign-in", request.url);
  // Next.js normalizes loopback hostnames internally. Keep the origin used by the browser.
  const port = signIn.port ? `:${signIn.port}` : "";
  if (signIn.hostname === "localhost" && request.headers.get("host") === `127.0.0.1${port}`) signIn.hostname = "127.0.0.1";
  signIn.searchParams.set("redirect_url", intendedPath(request.nextUrl.pathname + request.nextUrl.search));
  return NextResponse.redirect(signIn);
}

const authorizedParties = process.env.CLERK_AUTHORIZED_PARTIES?.split(",").map(value => value.trim()).filter(Boolean);
const clerk = clerkMiddleware(async (session, request) => gate(request, Boolean((await session()).userId)), { authorizedParties });

export default clerkEnabled ? clerk : (request: NextRequest) => gate(request, false);

export const config = {
  matcher: ["/((?!_next/|.*\\.(?:css|js|svg|png|jpg|ico|woff2?)$).*)", "/api/:path*"],
};

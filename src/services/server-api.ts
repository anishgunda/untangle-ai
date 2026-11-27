import "server-only";
import { auth } from "@clerk/nextjs/server";
import { cookies } from "next/headers";
import { clerkEnabled } from "@/lib/auth-config";
import { demoCookieName } from "@/lib/demo-cookie";
import type { CancellationTask } from "@/types/domain";

const backend = (process.env.FASTAPI_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");

type ServerResult<T> = { ok: true; data: T } | { ok: false; status: number };

async function serverApi<T>(path: string): Promise<ServerResult<T>> {
  const headers = new Headers({ Accept: "application/json" });
  const token = clerkEnabled ? await (await auth()).getToken() : null;
  if (token) headers.set("Authorization", `Bearer ${token}`);
  else {
    const demo = (await cookies()).get(demoCookieName)?.value;
    if (!demo) return { ok: false, status: 401 };
    headers.set("Cookie", `${demoCookieName}=${encodeURIComponent(demo)}`);
  }
  try {
    const response = await fetch(`${backend}/api/v1${path}`, { headers, cache: "no-store", signal: AbortSignal.timeout(6000) });
    if (!response.ok) return { ok: false, status: response.status };
    const result = await response.json() as { data: T };
    return { ok: true, data: result.data };
  } catch {
    return { ok: false, status: 503 };
  }
}

export const readProfile = () => serverApi<{ mode: "demo" | "account"; workspaceId: string }>("/profile");
export const readTask = (id: string) => serverApi<CancellationTask>(`/tasks/${encodeURIComponent(id)}`);

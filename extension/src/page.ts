// build.mjs supplies this module from the shared browser observer.
export type Command = {
  id: string; tool: string; element?: string; direction?: string; url?: string;
  control?: Record<string, unknown>; expectedPath?: string; directUrl?: string;
};
export type Observation = {
  state: "ok" | "blocked" | "auth" | "stale" | "error";
  reason?: string; nextUrl?: string; ready?: boolean; evidence?: string[]; page?: { origin: string; path: string; public_route?: string };
};
export declare function inspectProvider(origin: string, command: Command): Promise<Observation>;

export type Command =
  | { id: string; tool: "observe_page" | "verify_cancellation" }
  | { id: string; tool: "click_element" | "highlight_element"; element: string }
  | { id: string; tool: "scroll_page"; direction: "up" | "down" };

export type Observation = {
  state: "ok" | "blocked" | "auth" | "stale" | "error";
  lines?: string[];
  elements?: { id: string; role: "link" | "button"; label: string; navigable: boolean }[];
  evidence?: string[];
};

export function inspectProvider(origin: string, command: Command): Observation {
  // This function is serialized by Chrome. It only uses the isolated world of the task tab.
  if (location.origin !== origin || /\/(?:ap\/|auth|login|sign[-_]?in|captcha|challenge|verification)(?:[/?-]|$)/i.test(location.pathname)) {
    return { state: "auth" };
  }
  const visible = (element: Element) => {
    const style = getComputedStyle(element);
    return !element.closest("[hidden],[inert],[aria-hidden=true]") && element.getClientRects().length > 0 &&
      style.visibility === "visible" && style.opacity !== "0" && style.display !== "none";
  };
  const sensitive = 'input[type=password],input[autocomplete=one-time-code],input[autocomplete=current-password],input[autocomplete=username],iframe[src*="captcha"],iframe[title*="challenge" i],[id*="captcha" i]';
  if (Array.from(document.querySelectorAll(sensitive)).some(visible)) return { state: "auth" };
  const headings = Array.from(document.querySelectorAll("h1,h2,[role=alert]")).filter(visible);
  if (headings.some(element => /^(sign in|log in|verify your identity|security check|enter.*code|are you a robot)\b/i.test(element.textContent?.trim() ?? ""))) {
    return { state: "auth" };
  }
  const globals = globalThis as typeof globalThis & { untanglePage?: Map<string, { node: Element; label: string; href: string | null }> };
  const redact = (value: string) => value.replace(/[^\s@]+@[^\s@]+|https?:\/\/\S+|(?:\d[ .()-]?){7,}|\b(?:password|token|otp|secret)\s*[:=]\s*\S+/gi, "[redacted]").replace(/\s+/g, " ").trim();
  const label = (node: Element) => redact(node.getAttribute("aria-label") || (node as HTMLElement).innerText || "").slice(0, 160);
  const purpose = /\b(membership|subscription|billing|plan|prime|renew|renewal|cancel|cancellation|offer|fee|discount|payment|end|manage|account|sign in|continue|confirm|help)\b/i;
  // Follow only plain same-origin informational links. Buttons, forms, cancellation links
  // and other ambiguous controls are left for the customer.
  function navigation(node: Element): URL | null {
    if (!(node instanceof HTMLAnchorElement) || !node.href || node.download || node.target ||
        node.closest("form") || node.hasAttribute("onclick")) return null;
    const next = new URL(node.href);
    const text = label(node);
    if (next.origin !== origin || next.username || next.password || next.search || next.hash ||
        !/\b(manage|membership|subscription|billing|help|settings|benefits|account|prime)\b/i.test(text) ||
        /cancel|confirm|end|disable|off\b|change|order|buy|accept|agree|remove|delete|logout|sign.out|checkout|payment|renew|purchase|pause|resume/i.test(text + " " + next.pathname)) return null;
    return /^(?:\/[a-z0-9][a-z0-9._-]*)+\/?$/i.test(next.pathname) ? next : null;
  }
  if (command.tool === "scroll_page") {
    window.scrollBy({ top: (command.direction === "up" ? -1 : 1) * Math.round(innerHeight * 0.76), behavior: "instant" });
    return { state: "ok" };
  }
  if (command.tool === "highlight_element" || command.tool === "click_element") {
    const entry = globals.untanglePage?.get(command.element);
    if (!entry?.node.isConnected || !visible(entry.node) || entry.label !== label(entry.node) ||
        entry.href !== entry.node.getAttribute("href")) return { state: "stale" };
    if (command.tool === "click_element") {
      const next = navigation(entry.node);
      if (!next) return { state: "blocked" };
      globals.untanglePage?.clear();
      // Use ordinary GET navigation instead of invoking arbitrary page event handlers.
      setTimeout(() => location.assign(next.href), 80);
      return { state: "ok" };
    }
    if (entry.node instanceof HTMLElement) {
      entry.node.scrollIntoView({ block: "center", behavior: "smooth" });
      const prior = entry.node.style.outline;
      const node = entry.node;
      node.style.outline = "3px solid #865aff";
      setTimeout(() => { if (node.style.outline === "rgb(134, 90, 255) solid 3px") node.style.outline = prior; }, 2300);
    }
    return { state: "ok" };
  }
  const candidates = Array.from(document.querySelectorAll("a[href],button,[role=button]"))
    .filter(node => visible(node) && !node.closest("header, footer") && purpose.test(label(node))).slice(0, 24);
  const snapshot = crypto.randomUUID();
  globals.untanglePage = new Map();
  const elements = candidates.map((node, index) => {
    const id = snapshot + ":" + index;
    const text = label(node);
    globals.untanglePage?.set(id, { node, label: text, href: node.getAttribute("href") });
    return { id, role: node instanceof HTMLAnchorElement ? "link" as const : "button" as const, label: text, navigable: !!navigation(node) };
  });
  const lines = Array.from(document.querySelectorAll("main h1,main h2,main h3,main p,[role=main] h1,[role=main] p,[role=alert]"))
    .filter(node => visible(node) && !node.closest("form, header, footer, [contenteditable], [role=dialog]"))
    .map(node => redact((node as HTMLElement).innerText ?? "").slice(0, 220))
    .filter(line => purpose.test(line) && !/\b(?:address|username|welcome|hello|card ending|member id|customer id)\b/i.test(line))
    .slice(0, 16);
  const evidence = [...headings, ...Array.from(document.querySelectorAll("main p"))]
    .filter(visible).map(node => redact((node as HTMLElement).innerText ?? "").slice(0, 220))
    .filter(line => /^(?:your prime membership (?:has ended|will end on|will not renew)|membership (?:cancelled|ends on)|auto-renewal is off|your subscription (?:will not renew|has been cancel(?:l)?ed|auto-renewal is (?:off|disabled)))\b/i.test(line)).slice(0, 8);
  return { state: "ok", lines, elements, evidence };
}

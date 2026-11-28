function inspectProvider(origin, command) {
    // This function is serialized by Chrome. It only uses the isolated world of the task tab.
    if (location.origin !== origin)
        return { state: "auth", reason: "outside_provider" };
    if (document.readyState === "loading" || document.querySelector('main[aria-busy="true"],[role=main][aria-busy="true"]'))
        return { state: "stale" };
    if (/\/(?:auth|login|sign[-_]?in|captcha|challenge|verification)(?:[./-]|$)/i.test(location.pathname)) {
        return { state: "auth" };
    }
    const visible = (element) => {
        const style = getComputedStyle(element);
        return !element.closest("[hidden],[inert],[aria-hidden=true]") && element.getClientRects().length > 0 &&
            (element.checkVisibility?.({ checkOpacity: true, checkVisibilityCSS: true }) ?? true) &&
            style.visibility === "visible" && style.opacity !== "0" && style.display !== "none";
    };
    const sensitive = 'input[type=password],input[autocomplete=one-time-code],input[autocomplete=current-password],form iframe[src*="captcha"],[role=dialog] iframe[src*="captcha"],iframe[title*="challenge" i]';
    if (Array.from(document.querySelectorAll(sensitive)).some(visible))
        return { state: "auth" };
    const headings = Array.from(document.querySelectorAll("h1,h2,[role=alert]")).filter(visible);
    if (headings.some(element => !element.closest("header, footer, nav") &&
        /^(sign in|log in|verify your identity|security check|enter.*code|are you a robot)\b/i.test(element.textContent?.trim() ?? ""))) {
        return { state: "auth" };
    }
    const globals = globalThis;
    const date = /\b(?:19|20)\d{2}-\d{2}-\d{2}\b/;
    const redact = (value) => value.replace(/\b(?:19|20)\d{2}-\d{2}-\d{2}\b|[^\s@]+@[^\s@]+|https?:\/\/\S+|(?:\d[ .()-]?){7,}|\b(?:password|passcode|token|otp|secret)\s*[:=]\s*\S+/gi,
        match => date.test(match) && match.length === 10 ? match : "[redacted]").replace(/\s+/g, " ").trim();
    const label = (node) => redact(node.getAttribute("aria-label") || node.innerText || "").slice(0, 160);
    const purpose = /\b(membership|subscription|billing|plan|prime|renew|renewal|cancel|cancellation|offer|fee|discount|payment|end|manage|account|sign in|continue|confirm|help|close|dismiss|got it)\b/i;
    // Follow plain informational links by GET. Action links and forms require the customer.
    function navigation(node) {
        if (!(node instanceof HTMLAnchorElement) || !node.href || node.download || node.target ||
            node.closest("form") || node.hasAttribute("onclick"))
            return null;
        const next = new URL(node.href);
        const text = label(node);
        const infoLink = /(?:^|\/)(?:cancellation|renewal)[-_/](?:options|settings|terms|policy|details|overview|help)\/?$/i.test(next.pathname) &&
            /^cancel subscription$/i.test(text);
        if (next.origin !== origin || next.username || next.password || next.search || next.hash || next.pathname.length > 240 ||
            !/\b(manage|membership|subscription|billing|help|settings|benefits|account|prime|cancellation|renewal)\b/i.test(text) ||
            /\b(?:cancel|confirm|end|disable|off|change|order|buy|accept|agree|remove|delete|logout|sign.out|checkout|payment|renew|purchase|pause|resume)\b/i.test((infoLink ? "" : text) + " " + next.pathname.replaceAll("_", "-")))
            return null;
        return /^(?:\/[a-z0-9][a-z0-9._-]*)+\/?$/i.test(next.pathname) ? next : null;
    }
    function describe(node, id) {
        const labelText = label(node);
        const dialog = node.closest("dialog[open]");
        const ariaRole = node.getAttribute("role");
        const role = node instanceof HTMLAnchorElement ? "link" : node.matches("summary") ? "summary"
            : (ariaRole === "tab" || ariaRole === "menuitem" ? ariaRole : "button");
        const target = document.getElementById(node.getAttribute("aria-controls") || "");
        const safeButton = node instanceof HTMLButtonElement && !node.disabled && node.getAttribute("aria-disabled") !== "true" &&
            !node.form && !node.hasAttribute("formaction");
        let context = "";
        let kind = "unknown";
        let destination = "";
        if (role === "link" && navigation(node)) {
            kind = "link";
            destination = navigation(node).pathname;
        } else if (role === "summary" && node.parentElement instanceof HTMLDetailsElement) {
            kind = "expand";
        } else if (safeButton && role === "tab" && target?.getAttribute("role") === "tabpanel" &&
            node.closest("[role=tablist]") && node.getAttribute("aria-selected") === "false") {
            kind = "tab";
            context = label(node.closest("[role=tablist]"));
        } else if (safeButton && node.getAttribute("aria-expanded") === "false" &&
            target && ["menu", "listbox", "navigation"].includes(target.getAttribute("role") || "")) {
            kind = "expand";
        } else if (safeButton && dialog && /^(close|dismiss|got it|close dialog)$/i.test(labelText)) {
            kind = "dismiss";
            context = label(dialog.querySelector("h1,h2,h3,[role=heading]") || dialog);
        }
        return { id, label: labelText, role, kind, destination, context };
    }
    if (command.tool === "scroll_page") {
        window.scrollBy({ top: (command.direction === "up" ? -1 : 1) * Math.round(innerHeight * 0.76), behavior: "instant" });
        return { state: "ok" };
    }
    if (command.tool === "highlight_element" || command.tool === "click_element") {
        const entry = globals.untanglePage?.get(command.element);
        if (!entry?.node.isConnected || !visible(entry.node) || entry.label !== label(entry.node) ||
            entry.href !== entry.node.getAttribute("href"))
            return { state: "stale" };
        if (command.tool === "click_element") {
            const current = describe(entry.node, command.element);
            const expected = command.control;
            if (!expected || Object.keys(current).some(key => current[key] !== expected[key]))
                return { state: "stale" };
            if (expected.action_class === "LOCAL_UI_STATE") {
                globals.untanglePage?.clear();
                if (current.kind === "dismiss") entry.node.closest("dialog[open]").close();
                else if (current.kind === "expand" && entry.node.matches("summary"))
                    entry.node.parentElement.open = true;
                else if (current.kind === "expand" || current.kind === "tab") entry.node.click();
                else return { state: "blocked" };
                return { state: "ok" };
            }
            if (expected.action_class !== "NAVIGATION")
                return { state: "blocked" };
            const next = navigation(entry.node);
            if (!next)
                return { state: "blocked" };
            globals.untanglePage?.clear();
            // Use ordinary GET navigation instead of invoking arbitrary page event handlers.
            return { state: "ok", nextUrl: next.href };
        }
        if (entry.node instanceof HTMLElement) {
            entry.node.scrollIntoView({ block: "center", behavior: "smooth" });
            const prior = entry.node.style.outline;
            const node = entry.node;
            node.style.outline = "3px solid #865aff";
            setTimeout(() => { if (node.style.outline === "rgb(134, 90, 255) solid 3px")
                node.style.outline = prior; }, 2300);
        }
        return { state: "ok" };
    }
    const priority = (node) => /\b(cancel|cancellation|renewal)\b/i.test(label(node)) ? 2 : Number(!!navigation(node));
    const candidates = Array.from(document.querySelectorAll("a[href],button,summary,[role=button],[role=tab],[role=menuitem]"))
        .filter(node => visible(node) && purpose.test(label(node)) &&
            (!node.closest("header, footer") || !["unknown", "dismiss"].includes(describe(node, "").kind)))
        .sort((left, right) => priority(right) - priority(left)).slice(0, 24);
    const snapshot = crypto.randomUUID();
    globals.untanglePage = new Map();
    const elements = candidates.map((node, index) => {
        const id = snapshot + ":" + index;
        const text = label(node);
        globals.untanglePage?.set(id, { node, label: text, href: node.getAttribute("href") });
        return describe(node, id);
    });
    const lines = Array.from(document.querySelectorAll("main h1,main h2,main h3,main p,[role=main] h1,[role=main] p,[role=alert],dialog[open] p,[role=dialog] p"))
        .filter(node => visible(node) && !node.closest("form, header, footer, [contenteditable]"))
        .map(node => redact(node.innerText ?? "").slice(0, 220))
        .filter(line => purpose.test(line) && !/\b(?:address|username|welcome|hello|card ending|member id|customer id)\b/i.test(line))
        .slice(0, 16);
    const facts = [];
    const fieldLabels = /^(?:(?:current|subscription|membership|plan|recurring|regular|standard|next|billing|automatic|auto|early|cancellation)[ -]+)*(?:plan|plan name|status|price|amount|amount per month|amount per year|cycle|frequency|period|billing|renewal|billing date|renewal date|payment date|renews on|renew|terms|policy|fee|fees|conditions)$/i;
    function addFact(key, value) {
        const name = redact(key).replace(/:$/, "");
        if (fieldLabels.test(name) && value && facts.length < 18)
            facts.push({ label: name.slice(0, 90), value: redact(value).slice(0, 180) });
    }
    for (const node of Array.from(document.querySelectorAll("main dt, [role=main] dt, main tr, [role=main] tr," +
        "main h2, main h3, main p, [role=main] p")).filter(visible)) {
        if (node.closest("form,[contenteditable],dialog,[role=dialog]")) continue;
        const sibling = node.nextElementSibling;
        if (node.matches("dt,h2,h3") && sibling?.matches("dd,p") && visible(sibling))
            addFact(node.innerText, sibling.innerText);
        if (node.matches("tr")) {
            const [key, value] = Array.from(node.children).filter(visible);
            if (key && value) addFact(key.innerText, value.innerText);
        }
        const [key, value] = node.innerText.split(/:\s+/, 2);
        if (value && !node.matches("tr")) addFact(key, value);
    }
    const offers = lines.filter(line => /\b(offer|discount|months? free|promotional|save|commitment)\b/i.test(line)).slice(0, 5);
    const evidence = [...headings, ...Array.from(document.querySelectorAll("main p"))]
        .filter(visible).map(node => redact(node.innerText ?? "").slice(0, 220))
        .filter(line => /^(?:your prime membership (?:has ended|will end on|will not renew)|membership (?:cancelled|ends on)|auto-renewal is off|your subscription (?:will not renew|has been cancel(?:l)?ed|auto-renewal is (?:off|disabled)))\b/i.test(line)).slice(0, 8);
    const title = redact(document.title || "");
    return { state: "ok", observation_id: snapshot, page: {title: purpose.test(title) ? title.slice(0, 140) : "Provider page",
        origin, path: "", account_visible: Array.from(document.querySelectorAll("a,button")).some(node =>
            visible(node) && /^(sign out|log out)$/i.test(label(node)))}, lines, controls: elements, facts, offers, evidence };
}

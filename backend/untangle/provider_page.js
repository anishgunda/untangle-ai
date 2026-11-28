async function inspectProvider(origin, command) {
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
    // Handoff probes return one boolean without serializing page content or input values.
    if (command.tool === "receipt_ready") {
        const ready = [...document.querySelectorAll("main h1,main h2,main p")].some(el => visible(el) && /^(membership cancell?ed|membership ends on|auto-renewal is off|your subscription (?:will not renew|has been cancell?ed|auto-renewal is (?:off|disabled))|your prime membership (?:has ended|will end on|will not renew)|offer applied|downgrade scheduled to)\b/i.test(el.innerText?.trim() || ""));
        return {state: "ok", ready};
    }
    if (command.tool === "billing_ready") {
        const billing = [...document.querySelectorAll("main h1,main h2,main dt")].some(el =>
            visible(el) && /\b(subscription|membership|billing|renewal|plan)\b/i.test(el.textContent || ""));
        const account = [...document.querySelectorAll("main dt,main p,button,a")].some(el =>
            visible(el) && /^(?:subscription status|auto-renewal|next renewal|sign out|log out)\b/i.test(el.textContent?.trim() || ""));
        return { state: "ok", ready: billing && account };
    }
    const pathKey = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(location.href))), n => n.toString(16).padStart(2, "0")).join("");
    if (command.expectedPath && command.expectedPath !== pathKey) return {state:"stale"};
    const globals = globalThis;
    const date = /\b(?:19|20)\d{2}-\d{2}-\d{2}\b/;
    const redact = (value) => value.replace(/\b(?:19|20)\d{2}-\d{2}-\d{2}\b|[^\s@]+@[^\s@]+|https?:\/\/\S+|(?:\d[ .()-]?){7,}|\b(?:password|passcode|token|otp|secret)\s*[:=]\s*\S+/gi,
        match => date.test(match) && match.length === 10 ? match : "[redacted]").replace(/\s+/g, " ").trim();
    const label = (node) => {
        const references = (node.getAttribute("aria-labelledby") || "").split(/\s+/)
            .map(id => document.getElementById(id)?.textContent).filter(Boolean).join(" ");
        return redact(references || node.getAttribute("aria-label") || node.innerText?.trim() ||
            node.getAttribute("title") || node.querySelector("svg title")?.textContent || "").slice(0, 160);
    };
    const navigationRegion = 'nav,aside,header,[role=navigation],[role=complementary],[role=banner],[role=menu],[role=menubar],[role=tablist],[aria-label*=settings i],[data-testid*=settings i]';
    const destructiveDialog = /\b(cancel(?:lation)?|delete|payment|checkout|purchase|retention|offer|confirm|security|sign[ -]?in)\b/i;
    const purpose = /\b(membership|subscription|billing|plan|prime|renew|renewal|cancel|cancellation|offer|fee|discount|payment|end|manage|account|sign in|continue|confirm|help|close|dismiss|got it|settings)\b/i;
    // Follow plain informational links by GET. Action links and forms require the customer.
    function navigation(node) {
        const href = node.getAttribute("href");
        if (!href || node.hasAttribute("download") || node.hasAttribute("target") ||
            node.closest("form") || node.hasAttribute("onclick"))
            return null;
        const next = URL.parse(href, location.href);
        if (!next) return null;
        const text = label(node);
        const infoLink = /(?:^|\/)(?:cancellation|renewal)[-_/](?:options|settings|terms|policy|details|overview|help)\/?$/i.test(next.pathname) &&
            /^(?:cancel subscription|cancellation options|cancellation settings|renewal settings)$/i.test(text);
        if (next.origin !== origin || next.username || next.password || next.search || next.hash || next.pathname.length > 240 ||
            !/\b(manage|membership|subscription|billing|help|settings|benefits|account|prime|cancellation|renewal|plans?)\b/i.test(text) ||
            /\b(?:cancel|confirm|end|disable|off|change|order|buy|accept|agree|remove|delete|logout|sign.out|checkout|payment|renew|purchase|pause|resume)\b/i.test((infoLink ? "" : text) + " " + next.pathname.replaceAll("_", "-")))
            return null;
        const loopbackFixture = ["127.0.0.1", "localhost"].includes(next.hostname);
        const routeWords = /^(?:account|accounts|billing|cancellation|options|policy|terms|settings|subscriptions?|memberships?|manage|management|plans?|my|profile|user|dashboard|services?|auto|renewal|renewals|preferences|payments?|overview|details|help|support|customer|portal|information|info|store|prime|benefits)$/i;
        if (!loopbackFixture && !next.pathname.split(/[/_.-]/).filter(Boolean).every(word => routeWords.test(word))) return null;
        return /^(?:\/[a-z0-9][a-z0-9._-]*)+\/?$/i.test(next.pathname) ? next : null;
    }
    function describe(node, id) {
        const labelText = label(node);
        const dialog = node.closest('dialog[open],[role="dialog"],[role="alertdialog"]');
        const ariaRole = node.getAttribute("role");
        const role = ["link", "tab", "menuitem", "button"].includes(ariaRole) ? ariaRole :
            node instanceof HTMLAnchorElement ? "link" : node.matches("summary") ? "summary" : "button";
        const region = node.closest(navigationRegion);
        const targetId = node.getAttribute("aria-controls") || "";
        const target = document.getElementById(targetId);
        const safeControl = node instanceof HTMLElement && !node.matches(":disabled,input,select,textarea") &&
            !node.closest('[aria-disabled="true"], form,[contenteditable="true"]') && !node.form &&
            !node.hasAttribute("formaction") && !node.hasAttribute("target") &&
            !node.closest("[href],[data-href],[data-url],[data-destination]");
        const dialogTitle = dialog ? label(dialog.querySelector("h1,h2,h3,[role=heading]") || dialog) : "";
        const context = dialogTitle || (region ? label(region).slice(0, 100) : "");
        const effect_hint = redact([node.id, targetId, node.getAttribute("name"), node.getAttribute("data-testid"),
            node.getAttribute("data-action")].filter(Boolean).join(" ")).slice(0, 240);
        let kind = "unknown";
        let destination = "";
        const link = ["link", "menuitem", "tab"].includes(role) && navigation(node);
        if (link && !node.closest('[aria-disabled="true"]')) {
            kind = "link";
            destination = link.pathname;
        } else if (safeControl && (!dialog || dialog.getAttribute("role") !== "alertdialog" && !destructiveDialog.test(dialogTitle))) {
            if (dialog && /^(close(?: dialog| modal| popup)?|dismiss|got it)$/i.test(labelText)) {
                kind = "dismiss";
            } else if (node.matches("summary") && node.parentElement instanceof HTMLDetailsElement) {
                kind = "expand";
            } else if (role === "tab" && node.closest("[role=tablist]")) {
                kind = "tab";
            } else if (node.hasAttribute("aria-expanded") && (target || ["true", "menu"].includes(node.getAttribute("aria-haspopup")))) {
                kind = "expand";
            } else if (node.getAttribute("aria-haspopup") === "menu" || (region &&
                (["tab", "menuitem"].includes(role) || (role === "link" || role === "button") &&
                    (node.matches('button,[role="button"],[role="link"]') && labelText)))) {
                kind = "scoped_ui";
            }
        }
        return { id, label: labelText, role, kind, destination, context, effect_hint };
    }
    async function clickAndSettle(node) {
        // Catch client-side renders and route changes without waiting for background traffic.
        await new Promise(resolve => {
            let quiet;
            const done = () => {
                observer.disconnect();
                clearTimeout(deadline);
                clearTimeout(quiet);
                resolve();
            };
            const observer = new MutationObserver(() => {
                clearTimeout(quiet);
                quiet = setTimeout(done, 125);
            });
            observer.observe(document.documentElement, {
                subtree: true, childList: true, attributes: true, characterData: true,
                attributeFilter: ["hidden", "open", "aria-expanded", "aria-selected", "aria-busy", "data-state"],
            });
            const deadline = setTimeout(done, 650);
            const dialog = node.closest("dialog[open]");
            if (describe(node, "").kind === "dismiss" && dialog) dialog.close();
            else node.click();
        });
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
            if (expected.action_class === "LOCAL_UI_INTERACTION") {
                const effect = [current.label, current.effect_hint.replace(/([a-z])([A-Z])/g, "$1 $2")].join(" ").replace(/[-_/]/g, " ");
                if (/\b(?:confirm|cancel|end|stop|delete|remove|purchase|order|checkout|accept|change|update|save|disable|downgrade|upgrade|submit|subscribe|apply|renew|pay|sign in|log out)\b/i.test(effect))
                    return {state: "blocked"};
                if (!["dismiss", "expand", "tab", "scoped_ui"].includes(current.kind) || command.directUrl)
                    return { state: "blocked" };
                globals.untanglePage?.clear();
                await clickAndSettle(entry.node);
                return { state: "ok" };
            }
            if (expected.action_class !== "SAFE_NAVIGATION")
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
    const candidates = Array.from(document.querySelectorAll("a[href],button,summary,[role=button],[role=tab],[role=menuitem],[role=link]"))
        .filter(node => visible(node) && (purpose.test(label(node)) || describe(node, "").kind !== "unknown"))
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
    const fieldLabels = /^(?:(?:current|subscription|membership|plan|recurring|regular|standard|next|billing|automatic|auto|early|cancellation)[ -]+)*(?:plan|plan name|status|price|amount|amount per month|amount per year|cycle|frequency|period|billing|renewal|billing date|renewal date|payment date|renews on|renew|terms|policy|fee|fees|conditions|lower tier|lower price|feature loss|effective date|commitment|account alias|service name|offer price|offer duration|offer terms|offer name|offer commitment|regular price after offer)$/i;
    function addFact(key, value) {
        const name = redact(key).replace(/:$/, "");
        if (name.toLowerCase() === "account alias" && !/^[•*]{2,}[- ]?[a-z0-9]{1,4}$/i.test(value.trim())) return;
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
        .filter(line => /^(?:your prime membership (?:has ended|will end on|will not renew)|membership (?:cancelled|ends on)|auto-renewal is off|offer applied|downgrade scheduled to|your subscription (?:will not renew|has been cancel(?:l)?ed|auto-renewal is (?:off|disabled)))\b/i.test(line)).slice(0, 8);

    const title = redact(document.title || "");
    // Only generic, token-free public management paths may leave the task tab.
    const publicPath = !location.search && !location.hash && /^\/(?:account|billing|subscriptions?|membership|manage|settings|plans?|cancellation|options|renewal)(?:\/(?:billing|subscriptions?|membership|manage|settings|plans?|cancellation|options|renewal))*\/?$/i.test(location.pathname);
    return { state: "ok", observation_id: snapshot, page: {title: purpose.test(title) ? title.slice(0, 140) : "Provider page",
        origin, path: pathKey, public_route: publicPath ? origin + location.pathname : undefined, account_visible: Array.from(document.querySelectorAll("a,button")).some(node =>
            visible(node) && /^(sign out|log out)$/i.test(label(node)))}, lines, controls: elements, facts, offers, evidence };
}

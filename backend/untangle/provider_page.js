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
    const path = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(location.href))), n => n.toString(16).padStart(2,"0")).join("");
    if (command.expectedPath && command.expectedPath !== path) return { state: "stale" };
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
    const prime = /^https:\/\/www\.amazon\.(?:co\.uk|com)$/.test(origin);
    const primeManagement = /^\/(?:gp\/primecentral|gp\/subs\/primeclub\/account\/homepage\.html)\/?$/i;
    const primeMenuLabel = /^(?:manage(?: my| your)?(?: prime)? membership|update,? cancel(?:,? and more)?)$/i;
    // Follow plain informational links by GET. Action links and forms require the customer.
    function navigation(node) {
        const href = node.getAttribute("href");
        if (!href || node.hasAttribute("download") || node.hasAttribute("target") ||
            node.closest("form") || node.hasAttribute("onclick"))
            return null;
        const next = URL.parse(href, location.href);
        if (!next) return null;
        const text = label(node);
        if (prime && next.origin === origin && !next.username && !next.password && primeManagement.test(next.pathname)
            && /\b(?:prime|membership)\b/i.test(text))
            return new URL(next.pathname, origin);
        const infoLink = /(?:^|\/)(?:cancellation|renewal)[-_/](?:options|settings|terms|policy|details|overview|help)\/?$/i.test(next.pathname) &&
            /^cancel subscription$/i.test(text);
        if (next.origin !== origin || next.username || next.password || next.search || next.hash || next.pathname.length > 240 ||
            !/\b(manage|membership|subscription|billing|help|settings|benefits|account|prime|cancellation|renewal)\b/i.test(text) ||
            /\b(?:cancel|confirm|end|disable|off|change|order|buy|accept|agree|remove|delete|logout|sign.out|checkout|payment|renew|purchase|pause|resume)\b/i.test((infoLink ? "" : text) + " " + next.pathname.replaceAll("_", "-")))
            return null;
        return /^(?:\/[a-z0-9][a-z0-9._-]*)+\/?$/i.test(next.pathname) ? next : null;
    }
    function menuTrigger(node) {
        return node.getAttribute("role") !== "menuitem" &&
            node.getAttribute("aria-haspopup") === "menu" && node.hasAttribute("aria-expanded");
    }
    function describe(node, id) {
        const rawLabel = label(node);
        const labelText = menuTrigger(node) && node.getAttribute("aria-expanded") === "false" &&
            (!rawLabel || /^(?:open )?(?:user|account|profile) menu$/i.test(rawLabel))
            ? "Open profile menu" : rawLabel;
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
            } else if (prime && primeManagement.test(location.pathname) && primeMenuLabel.test(labelText) &&
                node.hasAttribute("aria-expanded") && (target || node.getAttribute("aria-haspopup") === "menu")) {
                kind = "prime_menu";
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
    async function clickAndSettle(node, kind) {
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
            if (kind === "dismiss" && dialog) {
                dialog.close();
                return;
            }
            if (menuTrigger(node) && node.matches('[data-state="closed"][aria-expanded="false"]')) {
                // Pointer-driven menu libraries may never listen for a click on the trigger.
                node.dispatchEvent(new PointerEvent("pointerdown", {
                    bubbles: true, cancelable: true, composed: true, button: 0, buttons: 1,
                    pointerType: "mouse", isPrimary: true,
                }));
                queueMicrotask(() => {
                    if (node.isConnected && node.matches('[data-state="closed"][aria-expanded="false"]')) node.click();
                });
                return;
            }
            node.click();
        });
    }
    function highlight(node) {
        if (!(node instanceof HTMLElement)) return;
        node.scrollIntoView({ block: "nearest", behavior: "instant" });
        const previous = node.style.outline;
        node.style.outline = "3px solid #865aff";
        setTimeout(() => {
            if (node.style.outline === "rgb(134, 90, 255) solid 3px") node.style.outline = previous;
        }, 1800);
    }
    async function reveal(entry, expected) {
        if (!command.showAction) return true;
        highlight(entry.node);
        await new Promise(resolve => setTimeout(resolve, 180));
        return entry.node.isConnected && visible(entry.node) && entry.href === entry.node.getAttribute("href") &&
            Object.entries(describe(entry.node, command.element)).every(([key, value]) => expected[key] === value);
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
                const effect = (current.label + " " + current.effect_hint).replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_/-]/g, " ");
                if (current.kind !== "prime_menu" && /\b(cancel(?:lation)?|delete|remove|accept|agree|pay|purchase|buy|checkout|confirm|continue|submit|save|apply|change|update|disable|enable|upgrade|downgrade|subscribe|sign in|sign out|log in|log out|turn off|terminate|unsubscribe|redeem|reset|revoke)\b/i.test(effect))
                    return {state:"blocked"};
                if (!["dismiss", "expand", "tab", "scoped_ui", "prime_menu"].includes(current.kind) || command.directUrl)
                    return { state: "blocked" };
                if (!await reveal(entry, expected)) return { state: "stale" };
                globals.untanglePage?.clear();
                await clickAndSettle(entry.node, current.kind);
                return { state: "ok" };
            }
            if (expected.action_class !== "SAFE_NAVIGATION")
                return { state: "blocked" };
            if (!await reveal(entry, expected)) return { state: "stale" };
            const next = navigation(entry.node);
            if (!next)
                return { state: "blocked" };
            globals.untanglePage?.clear();
            // Use ordinary GET navigation instead of invoking arbitrary page event handlers.
            return { state: "ok", nextUrl: next.href };
        }
        highlight(entry.node);
        return { state: "ok" };
    }
    const priority = (node) => {
        const text = label(node);
        if (prime && (primeMenuLabel.test(text) || /^end (?:my |your )?membership$/i.test(text))) return 4;
        if ((menuTrigger(node) && node.getAttribute("aria-expanded") === "false") ||
            /^(?:settings|billing|(?:manage )?(?:my |your )?(?:subscription|membership))$/i.test(text)) return 3;
        return /\b(cancel|cancellation|renewal)\b/i.test(text) ? 2 : Number(!!navigation(node));
    };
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
    const routeWords = /^(?:account|accounts|billing|cancellation|options|policy|terms|settings|subscription|subscriptions|membership|memberships|manage|management|plan|plans|my|profile|user|dashboard|services|service|auto|renewal|renewals|preferences|payment|payments|overview|details|help|support|customer|portal|information|info)$/i;
    const route = new URL(location.href);
    const segments = route.pathname.replace(/^\/|\/$/g, "").split(/[\/_-]/);
    const publicRoute = route.protocol === "https:" && !route.search && !route.hash &&
        segments.every(word => routeWords.test(word)) && route.href.length <= 300 ? route.href : undefined;
    return { state: "ok", observation_id: snapshot, page: {title: purpose.test(title) ? title.slice(0, 140) : "Provider page",
        origin, path, public_route: publicRoute, account_visible: Array.from(document.querySelectorAll("a,button")).some(node =>
            visible(node) && /^(sign out|log out)$/i.test(label(node)))}, lines, controls: elements, facts, offers, evidence };
}

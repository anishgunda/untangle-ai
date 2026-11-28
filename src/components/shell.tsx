"use client";

import { UserButton } from "@clerk/nextjs";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, CalendarClock, ChevronDown, CircleHelp, Command, LayoutDashboard, ListFilter, Menu, Moon, PanelLeftClose, PanelLeftOpen, Search, Settings, Sparkles, Sun, Wallet, Zap } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { differenceInCalendarDays } from "date-fns";
import { Toaster } from "sonner";
import { BatchRunner } from "@/features/cancellation/batch-runner";
import { WorkspaceProvider, useWorkspace } from "@/hooks/workspace";
import { renewals, scopedActive, opportunities, renewalLabel } from "@/lib/finance";
import { workspaceService } from "@/services";
import { BrandMark, ProviderIcon } from "./common";
import { Button } from "./ui/button";
import { markModalTrigger, Modal } from "./ui/dialog";

const nav = [
  { href: "/dashboard", label: "Overview", Icon: LayoutDashboard },
  { href: "/subscriptions", label: "Subscriptions", Icon: Wallet },
  { href: "/savings", label: "Savings", Icon: Sparkles },
  { href: "/activity", label: "Activity", Icon: ListFilter },
  { href: "/settings", label: "Settings", Icon: Settings },
];

function Nav({ pathname, collapsed, close }: { pathname: string; collapsed?: boolean; close?: () => void }) {
  return <nav className="navigation" aria-label="Main navigation">
    <span className="nav-section">Workspace</span>
    {nav.map(({ href, label, Icon }) => {
      const active = pathname === href || pathname.startsWith(`${href}/`);
      return <Link key={href} href={href} onClick={close} aria-current={active ? "page" : undefined} title={collapsed ? label : undefined} className={`nav-link ${active ? "nav-active" : ""}`}><Icon size={18} strokeWidth={1.9} /><span>{label}</span></Link>;
    })}
  </nav>;
}

function ShellContent({ children, mode }: { children: ReactNode; mode: "account" | "demo" }) {
  const pathname = usePathname();
  const { data, run } = useWorkspace();
  const [collapsed, setCollapsed] = useState(false);
  const [dialog, setDialog] = useState<"menu" | "search" | "notifications" | "help" | null>(null);
  const [query, setQuery] = useState("");
  const settings = data?.settings;
  const name = settings?.name || (mode === "demo" ? "Alex Morgan" : "Member");
  const initials = name.trim().split(/\s+/).slice(0, 2).map(part => part[0]?.toUpperCase()).join("");
  const currentPage = nav.find(item => pathname.startsWith(item.href));
  const today = new Date();
  const notices = data && data.settings.renewalAlerts ? renewals(data.subscriptions, today).filter(({ item, date }) => Number(item.reminder || data.settings.reminder) > 0 && differenceInCalendarDays(date, today) <= Number(item.reminder || data.settings.reminder)) : [];
  const hasSavings = !!(data?.settings.savingsAlerts && opportunities(scopedActive(data.subscriptions, data.settings.currency)).length);
  const searchResults = (data?.subscriptions ?? []).filter(item => `${item.provider} ${item.plan}`.toLowerCase().includes(query.trim().toLowerCase())).slice(0, 8);
  const pageResults = query.trim() ? nav.filter(item => item.label.toLowerCase().includes(query.trim().toLowerCase())) : [];
  const close = () => setDialog(null);
  const show = (value: NonNullable<typeof dialog>) => {
    markModalTrigger();
    setQuery("");
    setDialog(value);
  };

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (dialog === "search") { setDialog(null); return; }
        if (!dialog) { markModalTrigger(); setQuery(""); setDialog("search"); }
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [dialog]);

  function theme() {
    if (!settings) return;
    const appearance = document.documentElement.classList.contains("dark") ? "light" : "dark";
    void run(() => workspaceService.updateSettings({ appearance }));
  }

  return <div className={`app-shell ${collapsed ? "sidebar-collapsed" : ""}`}>
    <a href="#main-content" className="skip-link">Skip to main content</a>
    <aside className="sidebar">
      <Link href="/dashboard" className="brand"><BrandMark /><span>Untangle <b>AI</b></span></Link>
      <Nav pathname={pathname} collapsed={collapsed} />
      <div className="sidebar-bottom">
        <button className="nav-link help-link" onClick={() => show("help")} title={collapsed ? "Help & support" : undefined}><CircleHelp size={18} /><span>Help &amp; support</span></button>
        <div className="sidebar-profile"><span className="avatar">{initials}</span><div><strong>{name}</strong><small>Personal workspace</small></div></div>
      </div>
    </aside>
    <div className="app-content">
      <header className="topbar">
        <div className="topbar-left">
          <Button className="desktop-collapse" size="icon" variant="ghost" onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>{collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}</Button>
          <Button className="mobile-menu" size="icon" variant="ghost" aria-label="Open navigation" onClick={() => show("menu")}><Menu size={21} /></Button>
          <span className="topbar-divider" /><span className="breadcrumb">{currentPage?.label ?? "Workspace"}</span>
        </div>
        <div className="topbar-right">
          <button className="global-search" onClick={() => show("search")} aria-label="Search workspace"><Search size={16} /><span>Search anything...</span><kbd><Command size={11} /> K</kbd></button>
          <Button size="icon" variant="ghost" aria-label="Notifications" className="notification-button" onClick={() => show("notifications")}><Bell size={18} />{(notices.length > 0 || hasSavings) && <span />}</Button>
          <Button size="icon" variant="ghost" className="theme-button" aria-label="Toggle light or dark appearance" onClick={theme} disabled={!settings}><Sun className="light-icon" size={18} /><Moon className="dark-icon" size={18} /></Button>
          {mode === "account" ? <div className="account-avatar"><UserButton /></div>
            : <Link href="/settings" className="topbar-profile" aria-label="Profile settings"><span className="avatar">{initials}</span><ChevronDown size={13} /></Link>}
        </div>
      </header>
      <main id="main-content" className="main-content" tabIndex={-1}>
        {mode === "demo" && <div className="panel demo-banner"><div><span className="badge badge-demo">Demo Mode</span><p>Sample data · Simulated cancellations</p></div><div><Link href="/sign-up" className="text-link">Create your own account</Link><form method="post" action="/api/v1/demo/session/exit"><Button type="submit" variant="ghost" size="small">Exit Demo</Button></form></div></div>}
        {children}
      </main>
    </div>
    <Modal open={dialog === "menu"} onOpenChange={open => { if (!open) close(); }} title="Untangle AI" description="Personal workspace navigation" side>
      <Nav pathname={pathname} close={close} />
    </Modal>
    <Modal open={dialog === "search"} onOpenChange={open => { if (!open) close(); }} title="Search workspace" description="Find a subscription or jump to a page.">
      <div className="modal-body search-body">
        <label className="input-with-icon"><Search size={17} /><input data-initial-focus placeholder="Search provider, plan or page…" value={query} onChange={event => setQuery(event.target.value)} aria-label="Search provider, plan or page" /></label>
        <div className="search-results">
          {pageResults.map(({ href, label, Icon }) => <Link key={href} href={href} onClick={close}><span className="soft-icon small-icon tone-violet"><Icon size={16} /></span><strong>{label}</strong></Link>)}
          {searchResults.map(item => <Link key={item.id} href={`/subscriptions/${item.id}`} onClick={close}><ProviderIcon item={item} /><div className="list-main"><strong>{item.provider}</strong><small>{item.plan}</small></div></Link>)}
          {!searchResults.length && !pageResults.length && <p className="muted">No matches found.</p>}
        </div>
      </div>
    </Modal>
    <Modal open={dialog === "notifications"} onOpenChange={open => { if (!open) close(); }} title="Notifications" description="Updates for your personal workspace.">
      <div className="modal-body search-results">
        {notices.map(({ item, date }) => <Link key={item.id} href={`/subscriptions/${item.id}`} onClick={close}><span className="soft-icon small-icon tone-violet"><CalendarClock size={17} /></span><div className="list-main"><strong>{item.provider} renews {renewalLabel(date, today).toLowerCase()}</strong><small>Renewal reminder</small></div></Link>)}
        {hasSavings && <Link href="/savings" onClick={close}><span className="soft-icon small-icon tone-mint"><Sparkles size={17} /></span><div className="list-main"><strong>Review overlapping subscriptions</strong><small>Savings opportunities</small></div></Link>}
        {!notices.length && !hasSavings && <p className="muted">You’re all caught up.</p>}
      </div>
      <footer className="modal-footer"><Button asChild><Link href="/settings" onClick={close}>Notification settings</Link></Button></footer>
    </Modal>
    <Modal open={dialog === "help"} onOpenChange={open => { if (!open) close(); }} title="Help & support" description="Get started with your demo workspace.">
      <div className="modal-body help-copy"><p><Wallet size={17} /> Add recurring payments from the Subscriptions page.</p><p><Sparkles size={17} /> Find estimated savings by reviewing overlapping categories.</p><p><Zap size={17} /> Open a subscription and choose Cancel with Untangle to try the simulator.</p></div>
    </Modal>
    <Toaster theme={settings?.appearance === "system" ? "system" : settings?.appearance ?? "light"} position="bottom-right" richColors />
  </div>;
}

export function Shell({ children, mode }: { children: ReactNode; mode: "account" | "demo" }) {
  return <WorkspaceProvider>{mode === "account" && <BatchRunner />}<ShellContent mode={mode}>{children}</ShellContent></WorkspaceProvider>;
}

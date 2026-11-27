"use client";

import { useClerk } from "@clerk/nextjs";
import { Download, RotateCcw } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { markModalTrigger, Modal } from "@/components/ui/dialog";
import { PageHeading, PageMotion, Panel } from "@/components/common";
import { useWorkspace } from "@/hooks/workspace";
import { workspaceService } from "@/services";
import { currencies, type WorkspaceData, type Settings as SettingsValues } from "@/types/domain";

function AccountSettings() {
  const clerk = useClerk();
  return <Button onClick={() => clerk.openUserProfile()}>Manage account</Button>;
}

type Preferences = Omit<SettingsValues, "email">;

function SettingsForm({ data }: { data: WorkspaceData }) {
  const { run } = useWorkspace();
  const [draft, setDraft] = useState<Partial<Preferences>>({});
  const { email, ...defaults } = data.settings;
  const values = { ...defaults, ...draft };
  const demo = data.mode === "demo";
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const dirty = JSON.stringify(values) !== JSON.stringify(defaults);
  const set = <K extends keyof Preferences>(key: K, value: Preferences[K]) => setDraft(previous => ({ ...previous, [key]: value }));
  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!values.name.trim()) { toast.error("Enter a display name."); return; }
    setBusy(true);
    const updated = { ...values, name: values.name.trim() };
    const changed = Object.fromEntries(Object.entries(updated).filter(([key, value]) => value !== defaults[key as keyof Preferences]));
    if (!Object.keys(changed).length) { setDraft({}); setBusy(false); return; }
    if (await run(() => workspaceService.updateSettings(changed), "Settings saved")) setDraft({});
    setBusy(false);
  }
  function exportData() {
    const blob = new Blob([JSON.stringify(data.subscriptions, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "untangle-subscriptions.json";
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast.success("Subscription export ready");
  }
  async function reset() {
    setBusy(true);
    if (await run(() => workspaceService.reset(), "Demo data reset")) {
      setConfirm(false);
      setDraft({});
    }
    setBusy(false);
  }
  return <>
    <form onSubmit={save} className="page-stack">
      <Panel title={demo ? "Demo profile" : "Profile"} description="Choose how your name appears in your workspace." action={!demo && <AccountSettings />}>
        <div className="form-grid settings-fields"><label>Display name<input required maxLength={60} value={values.name} onChange={event => set("name", event.target.value)} /></label>{!demo && <label>Account email<input type="email" readOnly value={email} /><span className="muted field-help">Manage your email in your Clerk account.</span></label>}</div>
      </Panel>
      <Panel title="Preferences" description="Set the dashboard currency and choose how the workspace looks.">
        <div className="form-grid settings-fields">
          <label>Default currency<select value={values.currency} onChange={event => set("currency", event.target.value as SettingsValues["currency"])}>{currencies.map(currency => <option key={currency}>{currency}</option>)}</select><span className="muted field-help">Spending and savings totals use this currency.</span></label>
          <label>Appearance<select value={values.appearance} onChange={event => set("appearance", event.target.value as SettingsValues["appearance"])}><option value="light">Light</option><option value="dark">Dark</option><option value="system">Follow system</option></select></label>
        </div>
      </Panel>
      <Panel title="Notifications" description="Choose which alerts appear in your workspace.">
        <div className="settings-toggles">
          <label className="toggle-row"><span><strong>Renewal reminders</strong><small>Use the subscription reminder interval or the workspace default.</small></span><input type="checkbox" className="switch" checked={values.renewalAlerts} onChange={event => set("renewalAlerts", event.target.checked)} /></label>
          <label className="toggle-row"><span><strong>Savings opportunities</strong><small>Show an alert when plans overlap in a category.</small></span><input type="checkbox" className="switch" checked={values.savingsAlerts} onChange={event => set("savingsAlerts", event.target.checked)} /></label>
          <label className="field block mt-2 max-w-xs">Default renewal reminder<select value={values.reminder} onChange={event => set("reminder", event.target.value as Preferences["reminder"])}><option value="">None</option>{[1, 3, 7, 14].map(days => <option key={days} value={days}>{days} {days === 1 ? "day" : "days"} before</option>)}</select></label>
        </div>
      </Panel>
      <div className="settings-save"><Button type="submit" variant="primary" disabled={!dirty || busy}>Save changes</Button></div>
    </form>
    <Panel title="Workspace data" description={demo ? "Sample data belongs to this temporary demo session." : "Download your saved subscription records."}>
      <div className="settings-data"><div><strong>Export subscriptions</strong><p>Download your subscription records in JSON format.</p></div><Button onClick={exportData}><Download size={16} /> Export JSON</Button></div>
      {demo && <div className="settings-data"><div><strong>Reset demo data</strong><p>Restore the original sample records and preferences for this session.</p></div><Button variant="danger" onClick={() => { markModalTrigger(); setConfirm(true); }}><RotateCcw size={16} /> Reset demo data</Button></div>}
    </Panel>
    <Modal open={confirm} onOpenChange={open => { if (!open && !busy) setConfirm(false); }} title="Reset demo data?" description="Subscriptions, cancellation history and preferences for this demo will be replaced with the original demo data.">
      <footer className="modal-footer"><Button data-initial-focus disabled={busy} onClick={() => setConfirm(false)}>Keep my data</Button><Button disabled={busy} variant="danger" onClick={() => void reset()}>Reset demo data</Button></footer>
    </Modal>
  </>;
}

export function Settings() {
  const { data } = useWorkspace();
  if (!data) return null;
  return <PageMotion><PageHeading title="Settings" description="Manage your profile, preferences and workspace data." /><SettingsForm data={data} /></PageMotion>;
}

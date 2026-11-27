import { CircleAlert, CircleCheck, Globe2, LockKeyhole, ScanLine, ShieldCheck } from "lucide-react";
import { ProviderIcon } from "@/components/common";
import { Button } from "@/components/ui/button";
import { money } from "@/lib/finance";
import type { BrowserStage, CancellationTask, Subscription } from "@/types/domain";

const pages: Record<BrowserStage, { path: string; action: string; title: string; description: string }> = {
  account: { path: "account", action: "Opening provider account", title: "Account overview", description: "Review your membership and billing preferences." },
  login: { path: "sign-in", action: "Waiting for simulated sign-in", title: "Sign in to continue", description: "Use the demo control below to continue as a signed-in customer." },
  membership: { path: "account/membership", action: "Locating cancellation options", title: "Manage membership", description: "Your current plan and billing information." },
  help: { path: "help/billing", action: "Looking through billing support", title: "Billing support", description: "Cancellation is listed under ‘Ending your membership’." },
  offer: { path: "account/membership/offer", action: "Waiting for your approval", title: "Stay for 30% less", description: "The simulated offer applies to the next payment. Standard pricing resumes after that." },
  receipt: { path: "account/membership/confirmation", action: "Checking confirmation", title: "Cancellation confirmation", description: "The simulated provider confirms that this membership will no longer renew." },
  error: { path: "account/membership", action: "Provider error", title: "Something went wrong", description: "The simulated provider could not load cancellation settings." },
};

export function BrowserViewer({ item, task, onLogin, busy }: { item: Subscription; task: CancellationTask; onLogin: () => void; busy: boolean }) {
  const page = pages[task.stage];
  const host = `${item.provider.toLowerCase().replaceAll(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "provider"}.example`;
  const Icon = task.stage === "login" ? LockKeyhole : task.stage === "receipt" ? CircleCheck : task.stage === "error" ? CircleAlert : task.stage === "offer" ? ShieldCheck : ScanLine;
  return <section className="browser-viewer panel" aria-label="Simulated browser preview">
    <div className="browser-tabs"><div className="traffic-lights" aria-hidden="true"><i /><i /><i /></div><span>Simulated browser</span><span className="badge badge-demo">Demo</span></div>
    <div className="browser-url"><LockKeyhole size={13} /><span>https://{host}/{page.path}</span></div>
    <div className="browser-canvas">
      <div className="browser-site"><ProviderIcon item={item} /><strong>{item.provider}</strong><Globe2 size={17} /></div>
      <div className="browser-page" key={task.stage}>
        <span className={`soft-icon tone-${task.stage === "error" ? "rose" : task.stage === "receipt" ? "mint" : "violet"}`}><Icon size={20} /></span>
        <h3>{page.title}</h3><p>{page.description}</p>
        {(task.stage === "membership" || task.stage === "offer") && <div className="browser-plan"><strong>{item.plan}</strong><span>{money(task.stage === "offer" ? item.amount * 0.7 : item.amount, item.currency)} · {item.cycle}</span></div>}
        {task.status === "waiting_for_login" && <Button variant="primary" onClick={onLogin} disabled={busy}>Simulate login completed</Button>}
      </div>
    </div>
    <footer className="browser-status"><span className={`stage-dot ${task.status === "failed" ? "stage-error" : ""}`} />{task.status === "paused" ? "Preview paused" : task.status === "cancelled" ? "Demo ended" : page.action}</footer>
  </section>;
}

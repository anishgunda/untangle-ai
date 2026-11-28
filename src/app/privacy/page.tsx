import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = { title: "Extension privacy" };

export default function ExtensionPrivacy() {
  return <main className="page-stack" style={{ maxWidth: 760, margin: "48px auto", padding: "0 20px" }}>
    <Link className="text-link" href="/">Untangle AI</Link>
    <h1>Extension privacy notice</h1>
    <section className="page-stack">
      <h2>What the extension reads</h2>
      <p>When you agree and start a cancellation, the extension works in one provider tab. You can choose an open billing tab or let Untangle open one. The extension reads selected visible text and controls, such as membership options, cancellation terms and confirmations. It pauses when it detects a sign-in or security check.</p>
      <p>You enter passwords and security codes directly on the provider’s website. The extension does not request access to browsing history or read authentication cookies or form-field values.</p>
    </section>
    <section className="page-stack">
      <h2>In-app browser</h2>
      <p>When Untangle opens an in-app browser, Browserbase hosts an isolated browser for the task and provides the interactive view. You can enter sign-in details directly on the provider’s page in that browser. Untangle does not request the contents of login fields and asks Browserbase to disable session recording and logging. Untangle closes the browser at the end of the task. Each new task starts in a fresh browser session.</p>
    </section>
    <section className="page-stack">
      <h2>How the information is used</h2>
      <p>Untangle’s FastAPI backend on Render sends redacted page details to H Company to guide the cancellation and help check its outcome. Untangle stores the task history and verified outcome in PostgreSQL on Supabase so you can see them in your account. Vercel serves the dashboard and routes its requests to the backend. Clerk handles account sign-in.</p>
      <p>Chrome temporarily stores browser task information while the extension is running. Untangle requests deletion of the H agent session 60 minutes after it finishes.</p>
    </section>
    <section className="page-stack">
      <h2>Your controls</h2>
      <p>You can pause or stop the task in Untangle, withdraw provider access in Chrome’s extension settings, or uninstall the extension. You make the final cancellation click on the provider’s website.</p>
      <p>Untangle’s use of information received from Chrome APIs follows the Chrome Web Store User Data Policy and its Limited Use requirements.</p>
    </section>
  </main>;
}

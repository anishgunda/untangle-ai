import Link from "next/link";
import { Bell, CalendarDays, Check, CreditCard, Layers3, LayoutDashboard, Music2, Play, ShieldCheck, Sparkles, TrendingUp } from "lucide-react";
import { BrandMark } from "@/components/common";
import "./landing.css";

const features = [
  { icon: Layers3, title: "See every subscription", description: "Keep plans, prices and renewal dates together. See how much they add up to each month and year." },
  { icon: CalendarDays, title: "Stay ahead of renewals", description: "See what’s due next and set reminders for charges you want to review before they renew." },
  { icon: TrendingUp, title: "Find room to save", description: "Spot overlapping subscriptions and compare the estimated cost of keeping them over the next year." },
];

function Wordmark() {
  return <Link href="/" className="landing-brand" aria-label="Untangle AI home"><BrandMark size={32} /><span>Untangle<span className="landing-brand-ai"> AI</span></span></Link>;
}

function DashboardPreview() {
  return <figure className="landing-preview">
    <div className="landing-preview-frame" aria-hidden="true">
      <div className="landing-preview-top">
        <div><BrandMark size={22} /><strong>Untangle AI</strong></div>
        <div><Bell size={15} /><span className="landing-preview-avatar">A</span></div>
      </div>
      <div className="landing-preview-main">
        <div className="landing-preview-title"><div><small>Subscription overview</small><strong>Good morning, Alex</strong></div><span>Sample workspace</span></div>
        <div className="landing-preview-metrics">
          <div><CreditCard size={15} /><span>Monthly spend</span><strong>£82.96</strong></div>
          <div><Layers3 size={15} /><span>Active subscriptions</span><strong>7</strong></div>
          <div><TrendingUp size={15} /><span>Potential savings</span><strong>£311.76<span>/yr</span></strong></div>
        </div>
        <div className="landing-preview-content">
          <div className="landing-preview-chart">
            <div className="landing-preview-panel-title"><strong>Spending trend</strong><small>6 months</small></div>
            <svg viewBox="0 0 250 104" className="landing-chart" fill="none">
              <defs><linearGradient id="landing-spend" x1="0" x2="0" y1="0" y2="1" gradientUnits="objectBoundingBox"><stop stopColor="#a594ff" stopOpacity=".36" /><stop offset="1" stopColor="#a594ff" stopOpacity=".015" /></linearGradient></defs>
              <path d="M8 20H242M8 45H242M8 70H242M8 95H242" stroke="#ebe8f2" strokeDasharray="3 4" />
              <path d="M8 81C29 80 40 72 55 68S86 70 103 55S135 47 150 46S177 37 195 34S224 41 242 19V95H8Z" fill="url(#landing-spend)" />
              <path d="M8 81C29 80 40 72 55 68S86 70 103 55S135 47 150 46S177 37 195 34S224 41 242 19" stroke="#7560ee" strokeWidth="2.4" strokeLinecap="round" />
              <circle cx="242" cy="19" r="3.5" fill="#7560ee" stroke="white" strokeWidth="1.4" />
            </svg>
            <div className="landing-chart-labels"><span>Jun</span><span>Jul</span><span>Aug</span><span>Sep</span><span>Oct</span><span>Nov</span></div>
          </div>
          <div className="landing-preview-renewals">
            <div className="landing-preview-panel-title"><strong>Upcoming renewals</strong></div>
            <div className="landing-preview-row"><span className="landing-preview-icon"><Play size={11} fill="currentColor" /></span><div><strong>Streamline</strong><small>In 2 days</small></div><b>£15.99</b></div>
            <div className="landing-preview-row"><span className="landing-preview-icon landing-preview-icon-green"><Music2 size={12} /></span><div><strong>Soundwave</strong><small>In 5 days</small></div><b>£10.99</b></div>
            <div className="landing-preview-row"><span className="landing-preview-icon landing-preview-icon-blue"><Layers3 size={12} /></span><div><strong>Cloudnest</strong><small>In 8 days</small></div><b>£2.99</b></div>
          </div>
        </div>
      </div>
    </div>
    <figcaption className="sr-only">Illustrative Untangle AI dashboard with example spending, savings estimates and upcoming renewals.</figcaption>
  </figure>;
}

export default function Home() {
  return <div className="landing">
    <header className="landing-header">
      <div className="landing-shell landing-nav">
        <Wordmark />
        <nav className="landing-nav-middle" aria-label="Product"><Link href="#features">Features</Link><Link href="#how-it-works">How it works</Link></nav>
        <nav className="landing-nav-account" aria-label="Account"><Link href="/sign-in" className="landing-sign-in">Sign in</Link><Link href="/sign-up" className="landing-button landing-button-primary landing-button-small">Sign up</Link></nav>
      </div>
    </header>
    <main>
      <section className="landing-hero">
        <div className="landing-shell landing-hero-layout">
          <div className="landing-hero-copy">
            <span className="landing-kicker"><LayoutDashboard size={15} /> Subscription tracker</span>
            <h1>Take control of <em>your subscriptions.</em></h1>
            <p>See what you pay for, know what’s about to renew, and find recurring costs you could cut. All from one dashboard.</p>
            <div className="landing-actions">
              <Link href="/sign-up" className="landing-button landing-button-primary">Get started</Link>
              <Link href="/sign-in#interactive-demo" className="landing-button landing-button-secondary"><Play size={16} /> Try the demo</Link>
            </div>
          </div>
          <DashboardPreview />
        </div>
      </section>
      <section className="landing-shell landing-features" id="features">
        <h2>Know where your money goes.</h2>
        <div className="landing-feature-grid">
          {features.map(({ icon: Icon, title, description }) => <article key={title}><span className="landing-feature-icon"><Icon size={21} /></span><h3>{title}</h3><p>{description}</p></article>)}
        </div>
      </section>
      <section className="landing-how" id="how-it-works">
        <div className="landing-shell landing-how-grid">
          <div className="landing-how-copy">
            <h2>See how assisted cancellation works.</h2>
            <p>Pick a subscription in the interactive demo and follow a simulated cancellation. Untangle pauses for your approval before the final step.</p>
            <Link href="/sign-in#interactive-demo" className="landing-button landing-button-secondary"><Play size={16} /> Open interactive demo</Link>
          </div>
          <div className="landing-flow">
            <div className="landing-flow-title"><span className="landing-feature-icon"><Sparkles size={20} /></span><div><strong>Cancel with Untangle</strong><small>Example demo task</small></div></div>
            <ol>
              <li><span><Check size={15} /></span><div><strong>Find the cancellation option</strong><small>Review the provider’s simulated membership settings.</small></div></li>
              <li><span><ShieldCheck size={16} /></span><div><strong>Review and approve</strong><small>You decide whether the task should continue.</small></div></li>
              <li><span><Check size={15} /></span><div><strong>Verify the result</strong><small>See the simulated confirmation in your activity history.</small></div></li>
            </ol>
          </div>
        </div>
      </section>
      <div className="landing-shell landing-cta-wrap">
        <section className="landing-cta"><div><h2>Get your recurring bills in one place.</h2><p>Start with one subscription and build your overview from there.</p></div><Link href="/sign-up" className="landing-button landing-button-primary">Create your account</Link></section>
      </div>
    </main>
    <footer className="landing-footer"><div className="landing-shell"><Wordmark /><nav aria-label="Footer"><Link href="/privacy">Privacy</Link><Link href="/sign-in">Sign in</Link><Link href="/sign-up">Sign up</Link></nav></div></footer>
  </div>;
}

"use client";

import { Activity, Archive, BookOpen, Box, CalendarDays, Check, Cloud, Dumbbell, Layers3, Music2, Pencil, Play, Plus, Trash2, TriangleAlert, X } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";
import { formatDistanceToNow, parseISO } from "date-fns";
import type { ActivityEvent, ActivityType, Subscription } from "@/types/domain";
import { useWorkspace } from "@/hooks/workspace";
import { Button } from "./ui/button";

const providerIcons = { play: Play, music: Music2, layers: Layers3, cloud: Cloud, pen: Pencil, fitness: Dumbbell, book: BookOpen, box: Box };
export function ProviderIcon({ item, large = false }: { item: Pick<Subscription, "icon" | "color">; large?: boolean }) {
  const Icon = providerIcons[item.icon] ?? Box;
  return <span className={`provider-icon tone-${item.color} ${large ? "provider-large" : ""}`} aria-hidden="true"><Icon size={large ? 28 : 17} strokeWidth={2} /></span>;
}

export function BrandMark({ size = 31 }: { size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden="true">
    <rect width="36" height="36" rx="10" fill="#7566F5" />
    <path d="M25.7 11.4c-2.1-2.1-5.4-2.1-7.5 0l-5.6 5.6a3.1 3.1 0 0 0 4.4 4.4l3.7-3.7m-10.4 6.9c2.1 2.1 5.4 2.1 7.5 0l5.6-5.6a3.1 3.1 0 0 0-4.4-4.4l-3.7 3.7" stroke="white" strokeWidth="2.45" strokeLinecap="round" />
  </svg>;
}

export function PageHeading({ title, description, children }: { title: string; description: string; children?: ReactNode }) {
  return <header className="page-heading"><div><h1>{title}</h1><p>{description}</p></div>{children}</header>;
}

export function Panel({ title, description, action, children, className = "" }: {
  title: string; description?: string; action?: ReactNode; children: ReactNode; className?: string;
}) {
  return <section className={`panel ${className}`}>
    <header className="panel-heading"><div><h2>{title}</h2>{description && <p>{description}</p>}</div>{action}</header>
    {children}
  </section>;
}

export function PageMotion({ children }: { children: ReactNode }) {
  const reduce = useReducedMotion();
  return <motion.div className="page-stack" initial={reduce ? false : { opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.22 }}>{children}</motion.div>;
}

export function Empty({ title, description, action, kind = "record" }: {
  title: string; description: string; action?: ReactNode; kind?: "record" | "calendar" | "activity" | "error";
}) {
  const Icon = { record: Archive, calendar: CalendarDays, activity: Activity, error: TriangleAlert }[kind];
  return <div className="empty"><span className="soft-icon tone-violet"><Icon size={21} /></span><h3>{title}</h3><p>{description}</p>{action}</div>;
}

export function WorkspaceGate({ children }: { children: ReactNode }) {
  const { data, error, refresh } = useWorkspace();
  if (error && !data) return <div className="panel"><Empty kind="error" title="Workspace unavailable" description="Your local data could not be opened." action={<Button onClick={() => void refresh()}>Try again</Button>} /></div>;
  if (!data) return <div className="page-stack" role="status" aria-label="Loading workspace"><div className="skeleton skeleton-header" /><div className="metric-grid">{[0, 1, 2, 3].map(index => <div className="skeleton skeleton-card" key={index} />)}</div><div className="skeleton skeleton-body" /></div>;
  return children;
}

export function StatusBadge({ status }: { status: Subscription["status"] }) {
  return <span className={`badge ${status === "active" ? "badge-good" : "badge-neutral"}`}><span />{status === "active" ? "Active" : "Cancelled"}</span>;
}

export const activityLabels: Record<ActivityType, string> = {
  added: "Added", edited: "Edited", deleted: "Deleted", attempt: "Cancellation started", approved: "Approved", rejected: "Declined", completed: "Cancelled", failed: "Cancellation failed", exited: "Cancellation exited",
};
const activityIcons = { added: Plus, edited: Pencil, deleted: Trash2, attempt: Activity, approved: Check, rejected: X, completed: Check, failed: TriangleAlert, exited: X };
export function ActivityRow({ event }: { event: ActivityEvent }) {
  const Icon = activityIcons[event.type];
  const color = ["approved", "completed", "added"].includes(event.type) ? "mint" : ["failed", "deleted"].includes(event.type) ? "rose" : "violet";
  return <div className="activity-row"><span className={`soft-icon small-icon tone-${color}`}><Icon size={15} /></span><div className="list-main"><strong>{event.provider}</strong><small>{event.detail}</small></div><time dateTime={event.at}>{formatDistanceToNow(parseISO(event.at), { addSuffix: true })}</time></div>;
}

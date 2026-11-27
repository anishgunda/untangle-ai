"use client";

import { useQuery } from "@tanstack/react-query";
import { format, isToday, isYesterday, parseISO } from "date-fns";
import { useState } from "react";
import { ActivityRow, Empty, PageHeading, PageMotion, activityLabels } from "@/components/common";
import { Button } from "@/components/ui/button";
import { loadActivity } from "@/services";
import { activityTypes, type ActivityEvent, type ActivityType } from "@/types/domain";

export function Activity() {
  const [filter, setFilter] = useState<ActivityType | "">("");
  const [page, setPage] = useState(1);
  const query = useQuery({ queryKey: ["activity", page, filter], queryFn: ({ signal }) => loadActivity(page, filter, signal) });
  const groups = new Map<string, ActivityEvent[]>();
  for (const event of query.data?.items ?? []) {
    const date = parseISO(event.at);
    const label = isToday(date) ? "Today" : isYesterday(date) ? "Yesterday" : format(date, "EEEE, d MMMM yyyy");
    const group = groups.get(label);
    if (group) group.push(event);
    else groups.set(label, [event]);
  }
  const totalPages = Math.max(1, Math.ceil((query.data?.total ?? 0) / (query.data?.limit ?? 25)));
  return <PageMotion>
    <PageHeading title="Activity" description="A record of subscription changes and simulated cancellation decisions."><select aria-label="Filter activity by type" value={filter} onChange={event => { setFilter(event.target.value as ActivityType | ""); setPage(1); }}><option value="">All activity</option>{activityTypes.map(type => <option key={type} value={type}>{activityLabels[type]}</option>)}</select></PageHeading>
    <section className="panel activity-page" aria-label="Activity history">
      {query.isPending ? <div className="skeleton skeleton-body" role="status" aria-label="Loading activity" /> : query.error
        ? <Empty kind="error" title="Activity unavailable" description={query.error.message} action={<Button onClick={() => void query.refetch()}>Try again</Button>} />
        : groups.size ? [...groups].map(([label, events]) => <section className="activity-group" key={label}><h2>{label}</h2><div className="panel-list">{events.map(event => <ActivityRow key={event.id} event={event} />)}</div></section>)
          : <Empty kind="activity" title="No activity found" description={filter ? "Choose a different event type to see more activity." : "Subscription changes will appear here."} action={filter ? <Button onClick={() => { setFilter(""); setPage(1); }}>Clear filter</Button> : undefined} />}
      {query.data && (totalPages > 1 || page > 1) && <footer className="directory-footer button-row">
        <Button size="small" disabled={page === 1} onClick={() => setPage(previous => previous - 1)}>Previous</Button>
        <span>Page {page} of {totalPages}</span>
        <Button size="small" disabled={page >= totalPages} onClick={() => setPage(previous => previous + 1)}>Next</Button>
      </footer>}
    </section>
  </PageMotion>;
}

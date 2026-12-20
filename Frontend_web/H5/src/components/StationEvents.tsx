import { useState } from "react";
import { Link } from "react-router";
import { ArrowDownLeft, ArrowUpRight, ChevronRight, Package } from "lucide-react";
import type { AgentEvent } from "../api/agentTypes";
import { cameras, eventPage, eventStreams, roleOf, todayWindow, type EventFilter } from "../api/monitor";
import { useLoad } from "../hooks";
import { timeLabel } from "../format";
import { EmptyState, ErrorState, Spinner } from "./ui";

const actions = { in: "进门", out: "出门", interaction: "货架交互" };
const icons = { in: ArrowDownLeft, out: ArrowUpRight, interaction: Package };

export function actionLabel(event: AgentEvent) {
  if (event.action !== "interaction") return actions[event.action];
  const shelf = event.shelf_id == null ? "货架未知" : event.shelf_id + " 号货架";
  return shelf + " · " + (event.levels && event.levels > 0 ? "第 " + event.levels + " 层" : "层数未知");
}

export function EventRows({ items }: { items: AgentEvent[] }) {
  return items.map(event => {
    const Icon = icons[event.action];
    return <Link key={event.id} className="station-row" to={"/events/" + event.id}>
      <span className={"action-mark action-mark--" + event.action}><Icon size={18} /></span>
      <span className="station-row__text">
        <strong>{actionLabel(event)}</strong>
        <small>{cameras[roleOf(event)].name} · {event.human_id ?? "未识别人物"}</small>
      </span>
      <small>{timeLabel(event.started_at)}</small>
      <ChevronRight size={15} />
    </Link>;
  });
}

// The component owns one query. Changing a filter remounts it with fresh cursors.
export function EventFeed({ filter = "all", today = false }: { filter?: EventFilter; today?: boolean }) {
  return <PagedEvents key={filter + today} filter={filter} today={today} />;
}

function PagedEvents({ filter, today }: { filter: EventFilter; today: boolean }) {
  const [query, setQuery] = useState(() => ({ streams: eventStreams(filter, today ? todayWindow() : undefined), previous: [] as AgentEvent[] }));
  const page = useLoad(async signal => ({ ...await eventPage(query.streams, signal), query }), [query]);
  const pending = page.loading || (!!page.data && page.data.query !== query && !page.error);
  const items = pending || page.error ? query.previous : [...query.previous, ...(page.data?.items ?? [])];
  const next = page.data?.next;
  return <section className="card station-list">
    <EventRows items={items} />
    {pending ? <Spinner /> : page.error ? <ErrorState error={page.error} onRetry={page.reload} />
      : !items.length ? <EmptyState title="暂无事件" />
      : next && <button className="btn btn--ghost btn--block" onClick={() => setQuery({ streams: next, previous: items })}>加载更多</button>}
  </section>;
}

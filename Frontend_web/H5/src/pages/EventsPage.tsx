import { useState } from "react";
import { useNavigate } from "react-router";
import { RefreshCw } from "lucide-react";
import type { FeedFilter, MonitorEvent } from "../api/monitor";
import { EventRow } from "../components/EventRow";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner, Tag } from "../components/ui";
import { useEventFeed } from "../hooks";

const TABS: Array<{ key: FeedFilter; label: string }> = [
  { key: "all", label: "全部事件" },
  { key: "door", label: "门口(进出)" },
  { key: "shelf", label: "货架(交互)" },
];

export default function EventsPage() {
  const navigate = useNavigate();
  const [filter, setFilter] = useState<FeedFilter>("all");
  const feed = useEventFeed(filter);
  const openEvent = (event: MonitorEvent) => navigate(`/events/${event.id}`);

  return (
    <div className="page">
      <div className="ambient" aria-hidden />
      <header className="tab-header">
        <h1>事件</h1>
        <IconButton label="刷新" className="glass-btn" onClick={feed.reload}>
          <RefreshCw size={19} />
        </IconButton>
      </header>
      <main className="page__content">
        <p className="notice">事件来自后端真实记录,按动作归类:进出归门口,货架交互归货架;每条事件保留原始机位编号供核查。</p>
        <div className="chip-row" role="tablist" aria-label="事件筛选">
          {TABS.map((tab) => (
            <button key={tab.key} type="button" role="tab" aria-selected={filter === tab.key}
              className={"chip" + (filter === tab.key ? " is-active" : "")}
              onClick={() => setFilter(tab.key)}>
              {tab.label}
            </button>
          ))}
        </div>

        {feed.loading && feed.items.length === 0 ? (
          <div className="card"><Spinner label="正在读取事件…" /></div>
        ) : feed.error && feed.items.length === 0 ? (
          <div className="card"><ErrorState error={feed.error} title="事件加载失败" onRetry={feed.reload} /></div>
        ) : feed.items.length === 0 ? (
          <div className="card">
            <EmptyState title="暂无事件" detail="当前筛选下没有后端记录;新的事件会实时出现。" />
          </div>
        ) : (
          <>
            <p className="sheet-note">已加载 {feed.items.length} 条 · 按事件编号倒序</p>
            <ol className="timeline" aria-label="事件列表">
              {feed.items.map((event) => (
                <EventRow key={event.id} event={event} onOpen={openEvent} />
              ))}
            </ol>
            {feed.error && (
              <p className="sheet-note" role="alert">
                继续加载失败,已加载结果保留。{" "}
                <button type="button" className="text-button" onClick={feed.loadMore}>重试</button>
              </p>
            )}
            {feed.hasMore ? (
              <div className="feed-more">
                <button type="button" className="btn btn--ghost" disabled={feed.loadingMore} onClick={feed.loadMore}>
                  {feed.loadingMore ? "加载中…" : "加载更多"}
                </button>
              </div>
            ) : (
              <p className="sheet-note">已显示全部事件。</p>
            )}
          </>
        )}
      </main>
      <BottomNav />
    </div>
  );
}

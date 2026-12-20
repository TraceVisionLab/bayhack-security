import { useNavigate } from "react-router";
import { MessageSquareText, RefreshCw } from "lucide-react";
import { listMonitorEvents, type MonitorEvent } from "../api/monitor";
import { EventRow } from "../components/EventRow";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner } from "../components/ui";
import { useLoad } from "../hooks";

export default function MessagesPage() {
  const navigate = useNavigate();
  const latest = useLoad((signal) => listMonitorEvents({ limit: 20 }, signal), []);
  const items = latest.data?.items ?? [];
  const openEvent = (event: MonitorEvent) => navigate(`/events/${event.id}`);

  return (
    <div className="page">
      <div className="ambient" aria-hidden />
      <header className="tab-header">
        <h1>消息</h1>
        <IconButton label="刷新" className="glass-btn" onClick={latest.reload}>
          <RefreshCw size={19} />
        </IconButton>
      </header>
      <main className="page__content">
        <p className="notice">
          <MessageSquareText size={15} aria-hidden /> 最新事件动态来自后端记录;点击条目查看录像与关键帧证据。
        </p>
        {latest.error ? (
          <div className="card"><ErrorState error={latest.error} title="消息读取失败" onRetry={latest.reload} /></div>
        ) : !latest.data ? (
          <div className="card"><Spinner label="正在读取最新事件…" /></div>
        ) : items.length === 0 ? (
          <div className="card"><EmptyState title="暂无新事件" detail="新的进出与货架交互会显示在这里。" /></div>
        ) : (
          <ol className="timeline" aria-label="最新事件消息">
            {items.map((event) => (
              <EventRow key={event.id} event={event} onOpen={openEvent} />
            ))}
          </ol>
        )}
      </main>
      <BottomNav />
    </div>
  );
}

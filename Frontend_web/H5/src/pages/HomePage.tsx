import { Link, useNavigate } from "react-router";
import { Bell, ChevronRight, RefreshCw } from "lucide-react";
import { cameras, getSummary } from "../api/monitor";
import { LivePreview } from "../components/LivePreview";
import { EventRows } from "../components/StationEvents";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner } from "../components/ui";
import { useLoad } from "../hooks";

export default function HomePage() {
  const navigate = useNavigate();
  const { data, loading, error, reload } = useLoad(getSummary, []);
  return <div className="page">
    <div className="ambient" aria-hidden />
    <main className="page__content">
      <header className="station-heading">
        <div><small>TraceScope Vision</small><h1>驿站监控</h1></div>
        <IconButton label="刷新" className="glass-btn" onClick={reload}><RefreshCw size={18} /></IconButton>
        <IconButton label="消息" className="glass-btn" onClick={() => navigate("/messages")}><Bell size={19} /></IconButton>
      </header>
      {!error && data && <section className="station-summary" aria-label="今日事件统计">
        {([["今日事件", data.total_count, "all"], ["门口进出", data.in_count + data.out_count, "door"],
          ["货架交互", data.interaction_count, "shelf"]] as const).map(([label,count,filter]) =>
          <Link key={filter} to={"/events?filter=" + filter + "&today=1"}><small>{label}</small><strong>{count}</strong></Link>)}
      </section>}
      <section className="preview-grid" aria-label="实时监控">
        {(["door", "shelf"] as const).map(role =>
          <article className="preview-tile" key={role}>
            <LivePreview role={role} />
            <Link to={"/devices/" + role} aria-label={"查看" + cameras[role].name + "实时画面"}>
              {cameras[role].name}<ChevronRight size={15} />
            </Link>
          </article>)}
      </section>
      <div className="station-title"><h2>最近事件</h2><Link to="/events">全部事件 <ChevronRight size={14} /></Link></div>
      <section className="card station-list">
        {error ? <ErrorState error={error} onRetry={reload} /> : loading || !data ? <Spinner />
          : data.recent_events.length ? <EventRows items={data.recent_events} /> : <EmptyState title="暂无事件" />}
      </section>
    </main>
    <BottomNav />
  </div>;
}

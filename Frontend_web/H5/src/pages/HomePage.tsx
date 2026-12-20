import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import {
  Box, ChevronRight, MessageSquareText, RefreshCw, ScanSearch, Search, Video,
} from "lucide-react";
import { getHomeSummary, type HomeSummary, type MonitorEvent } from "../api/monitor";
import { BrandWordmark } from "../components/BrandMark";
import { CameraPreview } from "../components/CameraPreview";
import { EventRow } from "../components/EventRow";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner, Tag } from "../components/ui";
import { actionLabel, timeLabel } from "../format";
import { useLoad } from "../hooks";
import { STATION_CAMERAS } from "../station";

export default function HomePage() {
  const navigate = useNavigate();
  const [keyword, setKeyword] = useState("");
  const summary = useLoad<HomeSummary>((signal) => getHomeSummary(signal), []);

  const data = summary.data;
  const doorCount = data ? data.in_count + data.out_count : null;
  const shelfCount = data ? data.interaction_count : null;
  const recent = data?.recent_events ?? [];
  const filtered = useMemo(() => {
    const key = keyword.trim().toLowerCase();
    if (!key) return recent;
    return recent.filter((e) =>
      [String(e.id), e.human_id ?? "", e.camera_id ?? "", actionLabel(e.action)]
        .some((value) => value.toLowerCase().includes(key)));
  }, [recent, keyword]);

  const openEvent = (event: MonitorEvent) => navigate(`/events/${event.id}`);

  return (
    <div className="page">
      <div className="ambient" aria-hidden />
      <section className="home-top" aria-label="首页工具区">
        <div className="home-top__bar">
          <BrandWordmark tone="dark" />
          <div className="home-top__actions">
            <IconButton label="消息中心" className="glass-btn" onClick={() => navigate("/messages")}>
              <MessageSquareText size={19} />
            </IconButton>
          </div>
        </div>
        <label className="home-search" aria-label="搜索最近事件">
          <Search size={19} aria-hidden />
          <input
            type="search"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
            placeholder="搜索最近事件(人物、编号或机位)"
          />
        </label>
      </section>

      <main className="page__content">
        <div className="section-title">
          <div className="section-title__main"><h2>驿站监控</h2></div>
          <div className="section-title__tools">
            {data?.latest_event_at && (
              <span className="section-title__count">最近事件 {timeLabel(data.latest_event_at)}</span>
            )}
            <IconButton label="刷新数据" className="glass-btn" onClick={summary.reload}>
              <RefreshCw size={19} />
            </IconButton>
          </div>
        </div>

        {summary.error ? (
          <div className="card">
            <ErrorState error={summary.error} title="驿站数据暂时无法加载" onRetry={summary.reload} />
          </div>
        ) : !data ? (
          <div className="card"><Spinner label="正在读取驿站数据…" /></div>
        ) : (
          <div className="stat-grid" aria-label="今日汇总">
            <div className="stat-tile"><strong>{data.total_count}</strong><small>今日事件</small></div>
            <div className="stat-tile"><strong>{doorCount}</strong><small>门口进出</small></div>
            <div className="stat-tile"><strong>{shelfCount}</strong><small>货架交互</small></div>
          </div>
        )}

        <div className="device-actions" aria-label="快捷入口">
          <button type="button" className="device-action" onClick={() => navigate("/events")}>
            <span className="device-action__icon"><Video size={16} aria-hidden /></span>
            <span><strong>全部事件</strong><small>按机位浏览</small></span>
            <ChevronRight size={15} aria-hidden />
          </button>
          <button type="button" className="device-action" onClick={() => navigate("/trace")}>
            <span className="device-action__icon"><ScanSearch size={16} aria-hidden /></span>
            <span><strong>AI 追溯</strong><small>查询人物与证据</small></span>
            <ChevronRight size={15} aria-hidden />
          </button>
          <button type="button" className="device-action" onClick={() => navigate("/devices/shelf")}>
            <span className="device-action__icon"><Box size={16} aria-hidden /></span>
            <span><strong>数字孪生</strong><small>查看现场模型</small></span>
            <ChevronRight size={15} aria-hidden />
          </button>
        </div>

        {STATION_CAMERAS.map((cam) => {
          const count = cam.key === "door" ? doorCount : shelfCount;
          return (
            <article className="card camera-card" key={cam.key}>
              <div className="camera-card__head">
                <h3>{cam.name}机位</h3>
                <Tag tone="blue">{count == null ? "今日 — 条" : `今日 ${count} 条`}</Tag>
              </div>
              <button
                type="button"
                className="camera-card__media"
                onClick={() => navigate(`/devices/${cam.key}`)}
                aria-label={`查看${cam.name}机位详情与事件`}
              >
                <CameraPreview role={cam.key} className="camera-card__preview" />
              </button>
              <div className="camera-card__foot">
                <span className="muted">
                  {cam.description} · {cam.actions.map(actionLabel).join(" / ")}
                </span>
                <button
                  type="button"
                  className="text-button"
                  onClick={() => navigate(`/devices/${cam.key}`)}
                >
                  查看事件<ChevronRight size={14} aria-hidden />
                </button>
              </div>
            </article>
          );
        })}

        <div className="section-title">
          <div className="section-title__main"><h2>最新事件</h2></div>
          <button type="button" className="text-button" onClick={() => navigate("/events")}>
            查看全部<ChevronRight size={14} aria-hidden />
          </button>
        </div>
        {summary.error ? (
          <div className="card">
            <EmptyState title="最新事件暂时无法加载" detail="上方卡片可重试;两个机位预览不受影响。" />
          </div>
        ) : !data ? (
          <div className="card"><Spinner label="正在读取最新事件…" /></div>
        ) : filtered.length === 0 ? (
          <div className="card">
            <EmptyState
              title={keyword.trim() ? "没有匹配的最近事件" : "暂无事件"}
              detail={keyword.trim() ? `未找到与“${keyword.trim()}”相关的事件。` : "新的进出与货架交互事件会显示在这里。"}
            />
          </div>
        ) : (
          <ol className="timeline" aria-label="最新事件">
            {filtered.map((event) => (
              <EventRow key={event.id} event={event} onOpen={openEvent} />
            ))}
          </ol>
        )}
      </main>
      <BottomNav />
    </div>
  );
}

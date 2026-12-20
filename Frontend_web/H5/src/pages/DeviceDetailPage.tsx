import { useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useParams, useSearchParams } from "react-router";
import { Expand, Pause, Play } from "lucide-react";
import { cameras, roleOf, type Role } from "../api/monitor";
import { getAgentEvent } from "../api/agentClient";
import { useLoad } from "../hooks";
import { LivePreview } from "../components/LivePreview";
import { StationTwin } from "../components/StationTwin";
import { EventFeed } from "../components/StationEvents";
import { BottomNav, ErrorState, IconButton, Spinner, SubHeader } from "../components/ui";

export default function DeviceDetailPage() {
  const { cameraId } = useParams();
  const [params] = useSearchParams();
  const eventId = params.get("event");
  if (cameraId !== "door" && cameraId !== "shelf") return <Navigate to="/" replace />;
  return <Device key={cameraId + ":" + eventId} role={cameraId} eventId={eventId} />;
}

function Device({ role, eventId }: { role: Role; eventId: string | null }) {
  const stage = useRef<HTMLDivElement>(null);
  const twin = useRef<HTMLElement>(null);
  useEffect(() => {
    if (eventId) twin.current?.scrollIntoView({ block: "center", behavior: "instant" });
  }, [eventId]);
  const [playing, setPlaying] = useState(true);
  const [fullError, setFullError] = useState(false);
  const detail = useLoad(eventId ? async signal => getAgentEvent(Number(eventId), signal) : null, [eventId]);
  const rec = detail.data?.recording;
  const seek = useMemo(() => rec?.started_at && rec.offset_seconds != null
    ? { startedAt: rec.started_at, ms: rec.offset_seconds * 1000 } : null, [rec]);
  if (detail.data && roleOf(detail.data.event) !== role) {
    return <Navigate replace to={"/devices/" + roleOf(detail.data.event) + "?event=" + eventId} />;
  }
  const fullscreen = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await stage.current?.requestFullscreen();
    } catch { setFullError(true); }
  };
  return <div className="page">
    <SubHeader title={cameras[role].name} back="/" />
    <main className="page__content">
      <div className="player-wrap station-player" ref={stage}>
        <LivePreview role={role} />
        {document.fullscreenEnabled && <IconButton label="全屏" onClick={fullscreen}><Expand size={19} /></IconButton>}
      </div>
      {fullError && <p className="muted">此浏览器无法进入全屏</p>}
      <section ref={twin} className="card video-view">
        <div className="card__head-row">
          <h2 className="card__title">驿站孪生{detail.data && " · 事件 " + detail.data.event.id}</h2>
          <button className="video-view__play" onClick={() => setPlaying(!playing)}>
            {playing ? <Pause size={14} /> : <Play size={14} />}{playing ? "暂停" : "播放"}
          </button>
        </div>
        {detail.error ? <ErrorState error={detail.error} onRetry={detail.reload} /> : detail.loading ? <Spinner />
          : eventId && !detail.data?.event.started_at ? <p>事件时间未知，无法定位</p>
          : <StationTwin eventId={eventId} seek={seek} playing={playing} className="video-view__stage" />}
        {detail.data && <Link className="btn btn--ghost btn--block" to={"/events/" + eventId}>查看事件详情</Link>}
      </section>
      <div className="station-title"><h2>{cameras[role].name}事件</h2><Link to={"/events?filter=" + role}>全部记录</Link></div>
      <EventFeed filter={role} />
    </main>
    <BottomNav />
  </div>;
}

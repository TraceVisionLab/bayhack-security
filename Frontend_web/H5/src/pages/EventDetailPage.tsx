import { useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { agentMediaUrl, getAgentEvent } from "../api/agentClient";
import type { AgentEventDetail, AgentFrame } from "../api/agentTypes";
import { cameras, roleOf } from "../api/monitor";
import { PersonCover } from "../components/PersonCover";
import { actionLabel } from "../components/StationEvents";
import { BottomNav, ErrorState, Sheet, Spinner, SubHeader, Tag } from "../components/ui";
import { fullTimeLabel, offsetLabel } from "../format";
import { useLoad } from "../hooks";

export default function EventDetailPage() {
  const { eventId } = useParams();
  return <EventDetail key={eventId} id={Number(eventId)} />;
}

function EventDetail({ id }: { id: number }) {
  const detail = useLoad(async signal => getAgentEvent(id, signal), [id]);
  return <div className="page">
    <SubHeader title="事件详情" />
    <main className="page__content">
      {detail.error ? <ErrorState error={detail.error} onRetry={detail.reload} />
        : detail.data ? <Evidence detail={detail.data} /> : <Spinner />}
    </main>
    <BottomNav />
  </div>;
}

function FrameImage({ frame }: { frame: AgentFrame }) {
  const [failed, setFailed] = useState(false);
  const src = agentMediaUrl(frame.image_url, frame.image_available);
  return src && !failed ? <img src={src} alt={"第 " + frame.frame_index + " 帧"} onError={() => setFailed(true)} />
    : <span className="muted">图片缺失</span>;
}

function Evidence({ detail }: { detail: AgentEventDetail }) {
  const { event, frames, person, recording, video_analysis: analysis } = detail;
  const role = roleOf(event);
  const [frame, setFrame] = useState<AgentFrame | null>(null);
  const [failed, setFailed] = useState(false);
  const player = useRef<HTMLVideoElement>(null);
  const src = agentMediaUrl(recording.media_url, recording.media_available);
  const verdict = analysis?.interaction_review?.verdict;
  const results: Record<string, string> = { consistent: "一致", inconsistent: "不一致", inconclusive: "无法判定" };
  function seek(seconds: number | null) {
    const video = player.current;
    if (video && seconds != null && Number.isFinite(video.duration)) {
      video.currentTime = Math.max(0, Math.min(seconds, video.duration - 0.05));
    }
  }

  return <>
    <section className="card">
      <div className="card__head-row">
        <h2 className="card__title">{actionLabel(event)}</h2><Tag tone="blue">事件 {event.id}</Tag>
      </div>
      <div className="station-row">
        {person && <PersonCover person={person} />}
        <div className="station-row__text">
          <strong>{event.human_id ?? "未识别人物"}</strong>
          <small>{fullTimeLabel(event.started_at)} · {event.duration_ms == null ? "时长未知" : offsetLabel(event.duration_ms)}</small>
          <small>{cameras[role].name} · 摄像头 {event.camera_id ?? "未知"}</small>
        </div>
      </div>
      <Link className="btn btn--ghost btn--block" to={"/devices/" + role + "?event=" + event.id}>在驿站孪生中查看</Link>
    </section>

    <section className="card">
      <h2 className="card__title">事件录像 · {recording.id}</h2>
      {src && !failed ? <video ref={player} className="station-recording" controls playsInline preload="metadata"
        src={src} onError={() => setFailed(true)} onLoadedMetadata={() => seek(frame?.frame_offset_seconds ?? recording.offset_seconds)} />
        : <p className="muted">{src ? "录像加载失败或浏览器不支持此格式" : "暂无录像"}</p>}
      {src && failed && <a className="btn btn--ghost" href={src} download>下载原始录像</a>}
      {recording.offset_seconds == null && <p className="muted">事件时间未知</p>}
      <h3 className="card__title frame-title">关键帧 · {frames.length}</h3>
      {frames.length === 0 ? <p className="muted">暂无关键帧</p> :
        <div className="station-frames">{frames.map(item => <button key={item.id} onClick={() => {
          player.current?.pause();
          seek(item.frame_offset_seconds);
          setFrame(item);
        }}>
          <FrameImage frame={item} />
          第 {item.frame_index} 帧
        </button>)}</div>}
    </section>
    {frame && <Sheet title={"第 " + frame.frame_index + " 帧"} onClose={() => setFrame(null)}>
      <div className="station-frame"><FrameImage frame={frame} /></div>
      <p className="muted">{fullTimeLabel(frame.captured_at)}</p>
    </Sheet>}
    <section className="card station-analysis">
      <h2 className="card__title">视频分析</h2>
      {!analysis ? <p className="muted">暂无分析结果</p> : <>
        <Tag tone={analysis.status === "failed" ? "amber" : "blue"}>
          {{pending: "等待分析", running: "分析中", failed: "分析失败", completed: "分析完成"}[analysis.status]}
        </Tag>
        {verdict && <Tag>交互复核 · {results[verdict] ?? verdict}</Tag>}
        {analysis.description && <p>{analysis.description}</p>}
        {analysis.error_code && <p className="muted">{analysis.error_code}</p>}
      </>}
    </section>
  </>;
}

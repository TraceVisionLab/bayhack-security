import { useState } from "react";
import { createPortal } from "react-dom";
import { agentMediaUrl, getAgentEvent } from "../api/agentClient";
import type { AgentCitation, AgentFrame, AgentRecording } from "../api/agentTypes";
import { fullTimeLabel, timeLabel } from "../format";
import { useLoad } from "../hooks";
import { ErrorState, Sheet, Spinner, Tag } from "./ui";

const actions = { in: "进入", out: "离开", interaction: "货架交互" };

function Frame({ frame }: { frame: AgentFrame }) {
  const [failed, setFailed] = useState(false);
  const src = agentMediaUrl(frame.image_url, frame.image_available);
  if (!src || failed) return <span className="evidence-frame--missing">暂无关键帧 · 第 {frame.frame_index} 帧</span>;
  return <img className="result-card__frame" loading="lazy" src={src}
    onError={() => setFailed(true)} alt={"第 " + frame.frame_index + " 帧"} />;
}

export function AgentEvidence({ citations }: { citations: AgentCitation[] }) {
  const groups = new Map<number, AgentCitation[]>();
  for (const citation of citations) {
    const group = groups.get(citation.event_id);
    if (group) group.push(citation);
    else groups.set(citation.event_id, [citation]);
  }
  return (
    <div className="run-result__cards">
      {Array.from(groups, ([id, items]) => <EventCard key={id} citations={items} />)}
    </div>
  );
}

function EventCard({ citations }: { citations: AgentCitation[] }) {
  const [open, setOpen] = useState(false);
  const first = citations[0];
  const detail = useLoad(signal => getAgentEvent(first.event_id, signal), [first.event_id]);
  const frames = detail.data?.frames ?? [];
  const cited = new Set(citations.map(item => item.action_detail_id).filter(id => id !== null));
  const previews = cited.size ? frames.filter(frame => cited.has(frame.id)) : frames;
  const shelf = first.shelf_id ?? detail.data?.event.shelf_id;
  const level = first.levels ?? detail.data?.event.levels;
  const frameNumbers = [...new Set(citations.map(item => item.frame_index).filter(index => index !== null))];
  const event = detail.data?.event;
  return (
    <>
      <button type="button" className="result-card trace-text" onClick={() => setOpen(true)}>
        <span className="result-card__head">
          <strong>{actions[first.action]} · 事件 {first.event_id}</strong>
          <span className="mono muted">{timeLabel(first.started_at)}</span>
        </span>
        <span className="tag-row">
          <Tag tone="blue">{first.human_id ?? "人物未识别"}</Tag>
          {shelf && <Tag tone="silver">货架 {shelf}</Tag>}
          {level != null && <Tag tone="silver">{level > 0 ? "第 " + level + " 层" : "层数未知"}</Tag>}
        </span>
        {frameNumbers.length > 0 && <span>引用第 {frameNumbers.join("、")} 帧</span>}
        {previews.length > 0 && (
          <span className="result-card__frames">
            {previews.slice(0, 3).map(frame => <Frame key={frame.id} frame={frame} />)}
          </span>
        )}
        <span className="muted">录像 {first.recording_id} · 点击查看事件</span>
        {detail.error ? <span className="inline-error">事件详情读取失败</span>
          : detail.data && !previews.length && <span className="muted">暂无关键帧</span>}
      </button>
      {open && createPortal(
        <Sheet title={"事件 " + first.event_id} tall onClose={() => setOpen(false)}>
          {detail.error ? <ErrorState error={detail.error} onRetry={detail.reload} />
            : !detail.data || !event ? <Spinner label="正在读取事件…" /> : (
              <div className="option-list trace-text">
                <div className="detail-rows">
                  <div><span>事件</span>{actions[event.action]} · {fullTimeLabel(event.started_at)}</div>
                  <div><span>机位</span>{event.camera_id ?? "未知机位"}</div>
                  <div><span>人物</span>{event.human_id ?? "人物未识别"}</div>
                  {shelf && <div><span>货架</span>{shelf} · {level && level > 0 ? "第 " + level + " 层" : "层数未知"}</div>}
                </div>
                <h3 className="card__title">录像 {detail.data.recording.id}</h3>
                <RecordingPlayer recording={detail.data.recording} />
                <h3 className="card__title">关键帧</h3>
                {frames.length === 0 && <span className="muted">暂无关键帧</span>}
                {cited.size > previews.length && <span className="muted">部分引用帧已不可用</span>}
                {[...frames].sort((a, b) => Number(cited.has(b.id)) - Number(cited.has(a.id))).map(frame => (
                  <div key={frame.id}>
                    <div className="tag-row">
                      {cited.has(frame.id) && <Tag tone="blue">引用帧</Tag>}
                      <span>第 {frame.frame_index} 帧 {frame.captured_at && fullTimeLabel(frame.captured_at)}</span>
                    </div>
                    <Frame frame={frame} />
                  </div>
                ))}
              </div>
            )}
        </Sheet>, document.body
      )}
    </>
  );
}

function RecordingPlayer({ recording }: { recording: AgentRecording }) {
  const [failed, setFailed] = useState(false);
  const src = agentMediaUrl(recording.media_url, recording.media_available);
  if (!src || failed) return <div className="evidence-frame--missing">录像缺失或无法播放</div>;
  const offset = recording.offset_seconds;
  return (
    <>
      <video className="result-card__frame" controls playsInline preload="metadata" src={src}
        onError={() => setFailed(true)}
        onLoadedMetadata={event => {
          const video = event.currentTarget;
          if (offset !== null && Number.isFinite(video.duration)) {
            video.currentTime = Math.max(0, Math.min(offset, video.duration - 1));
          }
        }} />
      {offset === null && <span className="muted">事件时间未知，从头播放</span>}
    </>
  );
}

import { useEffect, useState } from "react";
import { UserRound } from "lucide-react";
import { createPortal } from "react-dom";
import { agentMediaUrl } from "../api/agentClient";
import type { AgentTrace, AgentTracePerson } from "../api/agentTypes";
import { fullTimeLabel, timeLabel } from "../format";
import { Sheet } from "./ui";

const actions = { in: "进入", out: "离开", interaction: "货架交互" };
const unknownKey = "__unknown__";

function Avatar({ src, label }: { src: string | null; label: string }) {
  const [failed, setFailed] = useState(false);
  const url = agentMediaUrl(src, !!src);
  if (!url || failed) {
    return (
      <span className="person-chip__avatar person-chip__avatar--empty" aria-hidden>
        <UserRound size={24} />
      </span>
    );
  }
  return <img className="person-chip__avatar" src={url} alt={label} loading="lazy" onError={() => setFailed(true)} />;
}

function Thumbnail({ src }: { src: string | null }) {
  const [failed, setFailed] = useState(false);
  const url = agentMediaUrl(src, !!src);
  if (!url || failed) return null;
  return <img className="trace-timeline__thumb" src={url} loading="lazy" alt="关键帧" onError={() => setFailed(true)} />;
}

function entryLabel(person: AgentTracePerson) {
  return person.human_id ?? "未识别";
}

function locationLabel(trace: AgentTrace) {
  const shelf = trace.anchor.shelf_id;
  const level = trace.anchor.levels;
  return "货架 " + (shelf ?? "未知") + " · " + (level != null && level > 0 ? "第 " + level + " 层" : "层数未知");
}

/** Person icon row for one lost trace: one chip per human_id plus the merged unidentified entry. */
export function LostTraceStrip({ trace }: { trace: AgentTrace }) {
  const [picked, setPicked] = useState<AgentTracePerson | null>(null);
  const entries = trace.unknown ? [...trace.persons, trace.unknown] : trace.persons;
  return (
    <section className="trace-strip trace-text" aria-label="涉及人物">
      <header className="trace-strip__head">
        <strong>涉及人物</strong>
        <span className="muted">
          {locationLabel(trace)} · {timeLabel(trace.window.window_start)} 至 {timeLabel(trace.window.window_end)}
        </span>
      </header>
      {entries.length === 0 ? (
        <p className="muted trace-strip__empty">
          {trace.conclusion === "location_incomplete" ? "入库记录缺少货架或层号，无法收敛人物。" : "时间窗内没有在该位置交互的人物。"}
        </p>
      ) : (
        <div className="person-strip">
          {entries.map(person => (
            <button key={person.human_id ?? unknownKey} type="button" className="person-chip"
              onClick={() => setPicked(person)} aria-label={"查看 " + entryLabel(person) + " 的时间线"}>
              <Avatar src={person.icon_url} label={entryLabel(person)} />
              <span className="person-chip__name">{entryLabel(person)}</span>
              <span className="person-chip__count">{person.event_count} 次交互</span>
            </button>
          ))}
        </div>
      )}
      <p className="trace-strip__note">{trace.note}</p>
      {picked && createPortal(
        <PersonTimelineSheet trace={trace} person={picked} onClose={() => setPicked(null)} />, document.body
      )}
    </section>
  );
}

/** Single player above a clickable timeline: a node switches the recording and seeks to its offset. */
export function PersonTimelineSheet({ trace, person, onClose }: {
  trace: AgentTrace; person: AgentTracePerson; onClose: () => void;
}) {
  const [current, setCurrent] = useState(0);
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [current]);
  const index = Math.min(current, person.timeline.length - 1);
  const event = person.timeline[index];
  const src = agentMediaUrl(event.media_url, !!event.media_url);
  const label = entryLabel(person);
  return (
    <Sheet title={label + " 的时间线"} tall onClose={onClose}>
      <div className="option-list trace-text">
        <div className="detail-rows">
          <div><span>人物</span>{label}</div>
          <div><span>交互</span>{person.event_count} 次 · {timeLabel(person.first_interacted_at)} ~ {timeLabel(person.last_interacted_at)}</div>
          <div><span>位置</span>{locationLabel(trace)}</div>
          <div><span>窗口</span>{fullTimeLabel(trace.window.window_start)} ~ {fullTimeLabel(trace.window.window_end)}</div>
        </div>
        <div className="trace-player">
          {src && !failed ? (
            <video key={event.event_id} className="result-card__frame trace-player__video" controls playsInline preload="metadata"
              src={src} onError={() => setFailed(true)}
              onLoadedMetadata={target => {
                const video = target.currentTarget;
                const offset = event.offset_seconds;
                if (offset !== null && Number.isFinite(video.duration)) {
                  video.currentTime = Math.max(0, Math.min(offset, Math.max(0, video.duration - 1)));
                }
              }} />
          ) : <div className="evidence-frame--missing">录像缺失或无法播放</div>}
          <p className="trace-player__caption">
            事件 {event.event_id} · {actions[event.action]} · {fullTimeLabel(event.started_at)}
            {event.offset_seconds === null && " · 事件时间未知，从头播放"}
          </p>
        </div>
        <h3 className="card__title">时间线</h3>
        <ol className="timeline trace-timeline">
          {person.timeline.map((item, position) => (
            <li key={item.event_id}>
              <button type="button" aria-current={position === index ? "step" : undefined}
                className={"timeline__item trace-timeline__item" + (position === index ? " is-current" : "")}
                onClick={() => setCurrent(position)}>
                <span className="timeline__rail"><i /></span>
                <span className="timeline__body">
                  <span className="timeline__head">
                    <span className="timeline__title">{actions[item.action]} · 事件 {item.event_id}</span>
                    <span className="timeline__time">{timeLabel(item.started_at)}</span>
                  </span>
                  <span className="timeline__sub">
                    货架 {item.shelf_id ?? "未知"} · {item.levels != null && item.levels > 0 ? "第 " + item.levels + " 层" : "层数未知"}
                    {" · 机位 " + (item.camera_id ?? "未知")}
                    {!item.media_url && " · 录像缺失"}
                  </span>
                  <Thumbnail src={item.thumbnail_url} />
                </span>
              </button>
            </li>
          ))}
          <li>
            <span className="timeline__item trace-timeline__item trace-timeline__item--end">
              <span className="timeline__rail"><i /></span>
              <span className="timeline__body">
                <span className="timeline__head">
                  <span className="timeline__title">窗口结束</span>
                  <span className="timeline__time">{timeLabel(trace.window.window_end)}</span>
                </span>
                <span className="timeline__sub">
                  {trace.window.anchor_outbound_at ? "包裹已出库，追溯截止于出库时刻。" : "截至查询时刻。"}
                </span>
              </span>
            </span>
          </li>
        </ol>
        <p className="sheet-note">{trace.note}</p>
      </div>
    </Sheet>
  );
}

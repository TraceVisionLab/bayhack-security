import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { Box, Check, ChevronLeft, ChevronRight, CircleHelp, Smartphone, X } from "lucide-react";
import { createReview, getEvent, getRecording, listEvents } from "../api/client";
import type { Decision, EventBundle, Recording, StationEvent } from "../api/types";
import { EvidenceFrame } from "../components/EvidenceFrame";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner, SubHeader, Tag } from "../components/ui";
import { DETECTION_LABEL, OBSERVATION_LABEL, SOURCE_LABEL, eventTypeLabel, offsetLabel, rangeLabel } from "../format";
import { useLoad } from "../hooks";
import { cameraName, useStation } from "../station";

interface Detail {
  bundle: EventBundle;
  recording: Recording;
  siblings: StationEvent[];
}

export default function EventDetailPage() {
  const { eventId = "" } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { station, mode } = useStation();
  const focus = params.get("evidence");
  const [reviewNote, setReviewNote] = useState("");
  const [reviewState, setReviewState] = useState<"idle" | "saving" | "saved">("idle");
  const [toast, setToast] = useState<string | null>(null);

  const detail = useLoad<Detail>(async (signal) => {
    const bundle = await getEvent(eventId, signal);
    const recording = await getRecording(bundle.event.recording_id, signal);
    const list = await listEvents({
      recording_id: recording.recording_id, camera_id: recording.camera_id, zone_id: bundle.event.zone_id,
      start_offset_ms: 0, end_offset_ms: recording.duration_ms,
    }, signal);
    return { bundle, recording, siblings: list.events };
  }, [eventId, mode]);

  const evidence = useMemo(() => [...(detail.data?.bundle.evidence ?? [])]
    .sort((a, b) => a.offset_ms - b.offset_ms || a.evidence_id.localeCompare(b.evidence_id)), [detail.data]);
  const [index, setIndex] = useState(0);
  useEffect(() => {
    const found = focus ? evidence.findIndex((item) => item.evidence_id === focus) : -1;
    setIndex(found >= 0 ? found : 0);
  }, [evidence, focus]);

  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), 2600);
    return () => clearTimeout(id);
  }, [toast]);

  const event = detail.data?.bundle.event;
  const recording = detail.data?.recording;
  const frame = evidence[index];
  const zones = recording ? (station.data?.cameras.find((c) => c.camera_id === recording.camera_id)?.zones ?? []) : [];
  const zoneLabel = zones.find((z) => z.zone_id === event?.zone_id)?.name ?? event?.zone_id ?? "";

  const submitReview = async (decision: Decision) => {
    if (!event || !recording || reviewState === "saving") return;
    setReviewState("saving");
    try {
      await createReview({
        eventId: event.event_id, decision,
        note: reviewNote.trim() || null,
        query: {
          recording_id: recording.recording_id, camera_id: recording.camera_id, zone_id: event.zone_id,
          start_offset_ms: 0, end_offset_ms: recording.duration_ms,
        },
      });
      setReviewState("saved");
      setToast("审核记录已保存,可在「我的」中查看");
    } catch {
      setReviewState("idle");
      setToast("保存失败,请稍后重试");
    }
  };

  return (
    <div className="page page--plain">
      <div className="ambient" aria-hidden />
      <SubHeader title="事件详情" back="/events"
        right={event && recording ? (
          <IconButton label="在数字孪生中查看" className="glass-btn"
            onClick={() => navigate(`/devices/${encodeURIComponent(recording.camera_id)}?event=${encodeURIComponent(event.event_id)}&t=${event.start_offset_ms}`)}>
            <Box size={19} />
          </IconButton>
        ) : undefined} />
      <main className="page__content">
        {detail.error ? (
          <div className="card"><ErrorState error={detail.error} title="事件详情读取失败" onRetry={detail.reload} /></div>
        ) : !detail.data || !event || !recording ? (
          <div className="card"><Spinner label="正在读取事件过程…" /></div>
        ) : (
          <>
            <section className="card detail-head">
              <h2>{eventTypeLabel(event.event_type)}</h2>
              <p className="muted">
                {cameraName(station.data, recording.camera_id)} · {zoneLabel} · {rangeLabel(event.start_offset_ms, event.end_offset_ms)}
              </p>
              {event.summary && <p className="detail-head__summary">{event.summary}</p>}
              <div className="tag-row">
                <Tag tone={event.observation_status === "candidate" ? "amber" : "green"}>{OBSERVATION_LABEL[event.observation_status]}</Tag>
                {DETECTION_LABEL[event.detection_source] && <Tag tone="neutral">{DETECTION_LABEL[event.detection_source]}</Tag>}
                {SOURCE_LABEL[recording.source_mode] && <Tag tone="blue">{SOURCE_LABEL[recording.source_mode]}</Tag>}
                {event.shelf_level != null && <Tag tone="silver">货架第 {event.shelf_level} 层</Tag>}
                {event.person_id && <Tag tone="blue">{event.person_id} · {event.track_key ?? ""}</Tag>}
              </div>
              <p className="id-line mono">事件 {event.event_id}{event.track_key ? ` · 轨迹 ${event.track_key}` : ""}</p>
            </section>

            <section className="card keyframes" aria-label="关键帧">
              <div className="card__head-row">
                <h3 className="card__title">关键帧</h3>
                {frame && <span className="muted mono">{index + 1} / {evidence.length} · {offsetLabel(frame.offset_ms)}</span>}
              </div>
              {frame ? (
                <>
                  <EvidenceFrame key={frame.evidence_id} evidence={frame} className="keyframes__frame" />
                  {frame.label && <p className="keyframes__caption">{frame.label}</p>}
                  <div className="keyframes__nav">
                    <IconButton label="上一帧" onClick={() => setIndex(index - 1)} disabled={index === 0}><ChevronLeft size={20} /></IconButton>
                    <span className="id-line mono">证据 {frame.evidence_id}</span>
                    <IconButton label="下一帧" onClick={() => setIndex(index + 1)} disabled={index >= evidence.length - 1}><ChevronRight size={20} /></IconButton>
                  </div>
                  <div className="keyframes__thumbs">
                    {evidence.map((item, i) => (
                      <button key={item.evidence_id} type="button" aria-label={`第 ${i + 1} 帧 ${offsetLabel(item.offset_ms)}`}
                        className={"thumb" + (i === index ? " is-active" : "")}
                        onClick={() => setIndex(i)}>
                        <EvidenceFrame evidence={item} className="thumb__frame" />
                      </button>
                    ))}
                  </div>
                </>
              ) : (
                <EmptyState title="该事件暂无可查看的关键帧" />
              )}
              <p className="sheet-note"><Smartphone size={13} aria-hidden /> 摄像头原片回放需官方 SDK,仅 App 可用;缩略图不证明连续轨迹。</p>
            </section>

            <section className="card review-card" aria-label="人工审核">
              <h3 className="card__title">人工审核</h3>
              <p className="sheet-note">人工决定与原始事件分开保存,不修改检测结果。</p>
              <textarea className="note-input" rows={2} maxLength={500} placeholder="填写核查备注(可选)"
                value={reviewNote} onChange={(e) => setReviewNote(e.target.value)} aria-label="审核备注" />
              <div className="review-actions">
                <button type="button" className="btn btn--success" disabled={reviewState !== "idle"}
                  onClick={() => void submitReview("confirmed")}>
                  <Check size={16} aria-hidden /> 确认
                </button>
                <button type="button" className="btn btn--danger-ghost" disabled={reviewState !== "idle"}
                  onClick={() => void submitReview("dismissed")}>
                  <X size={16} aria-hidden /> 排除
                </button>
                <button type="button" className="btn btn--ghost" disabled={reviewState !== "idle"}
                  onClick={() => void submitReview("uncertain")}>
                  <CircleHelp size={16} aria-hidden /> 待确认
                </button>
              </div>
              {reviewState === "saved" && <p className="review-saved">已保存到审核记录。</p>}
            </section>

            <section className="card">
              <h3 className="card__title">事件时间线</h3>
              <ol className="mini-timeline">
                {detail.data.siblings.map((item) => (
                  <li key={item.event_id}>
                    <button type="button" className={"mini-timeline__item" + (item.event_id === event.event_id ? " is-active" : "")}
                      aria-current={item.event_id === event.event_id}
                      onClick={() => navigate(`/events/${encodeURIComponent(item.event_id)}?recording=${encodeURIComponent(recording.recording_id)}`, { replace: true })}>
                      <span className="mini-timeline__time mono">{rangeLabel(item.start_offset_ms, item.end_offset_ms)}</span>
                      <span>{eventTypeLabel(item.event_type)}</span>
                      <span className="muted">{OBSERVATION_LABEL[item.observation_status]}</span>
                    </button>
                  </li>
                ))}
              </ol>
            </section>
          </>
        )}
      </main>
      <BottomNav />
      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
  );
}

import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { Box, ChevronRight } from "lucide-react";
import {
  getMonitorEvent, isAnalysisTerminal, mediaSrc, seekSecondsForEvent, seekSecondsForFrame,
  type MonitorEventDetail, type MonitorFrame,
} from "../api/monitor";
import { PersonCover } from "../components/PersonCover";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner, SubHeader, Tag } from "../components/ui";
import { actionLabel, durationLabel, fullTimeLabel, offsetLabel, timeLabel, verdictLabel } from "../format";
import { useLoad } from "../hooks";
import { cameraDef, roleOfAction } from "../station";

const CHECK_LABEL: Record<string, string> = {
  action: "动作", time_window: "时间窗", shelf_id: "货架编号", levels: "层号",
};

export default function EventDetailPage() {
  const { eventId = "" } = useParams();
  const navigate = useNavigate();
  const detail = useLoad<MonitorEventDetail>((signal) => getMonitorEvent(eventId, signal), [eventId]);
  const data = detail.data;
  const event = data?.event;
  const recording = data?.recording;
  const frames = data?.frames ?? [];

  const [frameIndex, setFrameIndex] = useState(0);
  const [seekSec, setSeekSec] = useState<number | null>(null);
  const [videoFailed, setVideoFailed] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  // Fresh event: start from its first frame and the server-side event offset.
  useEffect(() => {
    setFrameIndex(0);
    setVideoFailed(false);
    setSeekSec(data ? seekSecondsForEvent(data) : null);
  }, [eventId, data?.recording.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Keep polling the detail while the video analysis is still running.
  const analysis = data?.video_analysis ?? null;
  useEffect(() => {
    if (!analysis || isAnalysisTerminal(analysis)) return undefined;
    const id = setInterval(() => detail.reload(), 5000);
    return () => clearInterval(id);
  }, [analysis?.status, eventId]); // eslint-disable-line react-hooks/exhaustive-deps

  const seekVideo = (seconds: number) => {
    setSeekSec(seconds);
    const video = videoRef.current;
    if (video && Number.isFinite(video.duration) && video.duration > 0) {
      video.currentTime = Math.min(seconds, video.duration);
    }
  };

  const selectFrame = (index: number) => {
    setFrameIndex(index);
    const frame = frames[index];
    if (frame) {
      const seconds = seekSecondsForFrame(frame);
      if (seconds != null) seekVideo(seconds);
    }
  };

  const selectedFrame: MonitorFrame | undefined = frames[frameIndex];

  return (
    <div className="page page--plain">
      <div className="ambient" aria-hidden />
      <SubHeader title="事件详情" back="/events"
        right={event ? (
          <IconButton label="在数字孪生中查看" className="glass-btn"
            onClick={() => navigate(`/devices/${roleOfAction(event.action)}?event=${event.id}`)}>
            <Box size={19} />
          </IconButton>
        ) : undefined} />
      <main className="page__content">
        {detail.error ? (
          <div className="card"><ErrorState error={detail.error} title="事件详情读取失败" onRetry={detail.reload} /></div>
        ) : !data || !event || !recording ? (
          <div className="card"><Spinner label="正在读取事件过程…" /></div>
        ) : (
          <>
            <section className="card detail-head">
              <h2>{actionLabel(event.action)}</h2>
              <p className="muted">
                {cameraDef(roleOfAction(event.action)).name}机位 · 原始编号 {event.camera_id ?? "未编号"} · {timeLabel(event.started_at)}
              </p>
              <div className="tag-row">
                <Tag tone="blue">{cameraDef(roleOfAction(event.action)).name}机位</Tag>
                {event.action === "interaction" && event.shelf_id != null && (
                  <Tag tone="silver">货架 {event.shelf_id}{event.levels != null ? ` · 第 ${event.levels} 层` : ""}</Tag>
                )}
                <Tag>{durationLabel(event.duration_ms)}</Tag>
                {event.review_reasons && event.review_reasons.length > 0 && (
                  <Tag tone="amber">复核 {event.review_reasons.join("、")}</Tag>
                )}
              </div>
              <p className="id-line mono">事件 #{event.id} · 录像 #{recording.id}</p>
            </section>

            <section className="card" aria-label="录像核查">
              <div className="card__head-row">
                <h3 className="card__title">录像核查</h3>
                <Tag tone={recording.media_available && !videoFailed ? "blue" : "gray"}>
                  {recording.media_available && !videoFailed ? "可播放" : "不可用"}
                </Tag>
              </div>
              {recording.media_available && recording.media_url && !videoFailed ? (
                <>
                  <video
                    key={recording.id}
                    ref={videoRef}
                    className="event-video"
                    src={mediaSrc(recording.media_url) ?? undefined}
                    controls
                    preload="metadata"
                    playsInline
                    onLoadedMetadata={() => {
                      const video = videoRef.current;
                      if (video && seekSec != null && Number.isFinite(video.duration) && video.duration > 0) {
                        video.currentTime = Math.min(seekSec, video.duration);
                      }
                    }}
                    onError={() => setVideoFailed(true)}
                  />
                  <p className="sheet-note">
                    {seekSec != null
                      ? `已定位到事件偏移 ${offsetLabel(seekSec * 1000)} 处;点击关键帧可跳转到对应画面。`
                      : "服务端未给出事件偏移,从录像开头播放。"}
                  </p>
                </>
              ) : (
                <EmptyState title="录像暂不可用" detail="该事件的录像文件缺失或无法播放;关键帧与事件信息仍可查看。" />
              )}
            </section>

            <section className="card" aria-label="关键帧">
              <div className="card__head-row">
                <h3 className="card__title">关键帧</h3>
                {selectedFrame && (
                  <span className="muted mono">
                    第 {selectedFrame.frame_index} 帧 · {timeLabel(selectedFrame.captured_at)}
                  </span>
                )}
              </div>
              {frames.length === 0 ? (
                <EmptyState title="该事件暂无关键帧" detail="进出事件通常没有动作详情帧;可在上方录像中核查。" />
              ) : (
                <>
                  {selectedFrame && selectedFrame.image_available && selectedFrame.image_url ? (
                    <img className="frame-main" src={mediaSrc(selectedFrame.image_url) ?? undefined}
                      alt={`事件 ${event.id} 第 ${selectedFrame.frame_index} 帧`} />
                  ) : (
                    <EmptyState title="所选帧图片不可用" detail="该帧文件缺失,可在下方切换其他帧或查看录像。" />
                  )}
                  <div className="frame-grid">
                    {frames.map((frame, i) => (
                      <button key={frame.id} type="button"
                        className={"frame-btn" + (i === frameIndex ? " is-active" : "")}
                        aria-label={`第 ${frame.frame_index} 帧`}
                        onClick={() => selectFrame(i)}>
                        {frame.image_available && frame.image_url ? (
                          <img src={mediaSrc(frame.image_url) ?? undefined} alt="" loading="lazy" />
                        ) : (
                          <span className="frame-missing">帧 {frame.frame_index}<br />缺失</span>
                        )}
                      </button>
                    ))}
                  </div>
                </>
              )}
            </section>

            <section className="card" aria-label="人物">
              <h3 className="card__title">人物</h3>
              {data.person ? (
                <div className="person-row">
                  <PersonCover humanId={data.person.human_id}
                    coverAvailable={data.person.cover_available} coverUrl={data.person.cover_url} />
                  <span>
                    <strong className="mono">{data.person.human_id}</strong>
                    <br />
                    <button type="button" className="text-button"
                      onClick={() => navigate(`/profile?person=${encodeURIComponent(data.person!.human_id)}`)}>
                      查看人物档案<ChevronRight size={14} aria-hidden />
                    </button>
                  </span>
                </div>
              ) : (
                <p className="sheet-note">未识别到人物（该事件 human_id 为空）。</p>
              )}
            </section>

            <section className="card" aria-label="视频分析">
              <div className="card__head-row">
                <h3 className="card__title">视频分析</h3>
                {analysis && (
                  <Tag tone={analysis.status === "completed" ? "green" : analysis.status === "failed" ? "red" : "amber"}>
                    {analysis.status === "completed" ? "已完成" : analysis.status === "failed" ? "失败" : "分析中"}
                  </Tag>
                )}
              </div>
              {!analysis ? (
                <EmptyState title="尚未生成视频分析" detail="边缘复核完成后,结果会显示在这里。" />
              ) : analysis.status === "pending" || analysis.status === "running" ? (
                <Spinner label="视频正在分析中,页面会自动刷新结果…" />
              ) : analysis.status === "failed" ? (
                <p className="sheet-note" role="alert">
                  分析失败{analysis.error_code ? `（${analysis.error_code}）` : ""};事件录像与关键帧仍可核查。
                </p>
              ) : (
                <>
                  {analysis.description && <p className="analysis-desc">{analysis.description}</p>}
                  {analysis.interaction_review && (
                    <>
                      <dl className="info-grid">
                        <div><dt>总体判定</dt><dd>{verdictLabel(analysis.interaction_review.verdict)}</dd></div>
                        {Object.entries(analysis.interaction_review.checks).map(([key, check]) => (
                          <div key={key}>
                            <dt>{CHECK_LABEL[key] ?? key}</dt>
                            <dd>{verdictLabel(check.verdict)}{check.reason ? ` — ${check.reason}` : ""}</dd>
                          </div>
                        ))}
                        {analysis.interaction_review.observed && (
                          <div>
                            <dt>画面观察</dt>
                            <dd>
                              {analysis.interaction_review.observed.contact === "yes" ? "有手部接触 · " : ""}
                              {analysis.interaction_review.observed.shelf_id != null ? `货架 ${analysis.interaction_review.observed.shelf_id} · ` : ""}
                              {analysis.interaction_review.observed.levels != null ? `第 ${analysis.interaction_review.observed.levels} 层 · ` : ""}
                              {analysis.interaction_review.observed.start_ms != null && analysis.interaction_review.observed.end_ms != null
                                ? `${offsetLabel(analysis.interaction_review.observed.start_ms)}–${offsetLabel(analysis.interaction_review.observed.end_ms)}`
                                : ""}
                            </dd>
                          </div>
                        )}
                      </dl>
                      {analysis.interaction_review.evidence.length > 0 && (
                        <ul className="analysis-desc">
                          {analysis.interaction_review.evidence.map((item, i) => (
                            <li key={i}>
                              {item.note}（{offsetLabel(item.start_ms)}–{offsetLabel(item.end_ms)}
                              {item.frame_indices.length ? ` · 帧 ${item.frame_indices.join("、")}` : ""}）
                            </li>
                          ))}
                        </ul>
                      )}
                    </>
                  )}
                </>
              )}
            </section>

            <section className="card" aria-label="事件信息">
              <h3 className="card__title">事件信息</h3>
              <dl className="info-grid">
                <div><dt>事件编号</dt><dd className="mono">#{event.id}</dd></div>
                <div><dt>动作</dt><dd>{actionLabel(event.action)}</dd></div>
                <div><dt>原始机位编号</dt><dd className="mono">{event.camera_id ?? "未编号"}</dd></div>
                <div><dt>人物</dt><dd className="mono">{event.human_id ?? "未识别"}</dd></div>
                <div><dt>开始时间</dt><dd>{fullTimeLabel(event.started_at)}</dd></div>
                <div><dt>结束时间</dt><dd>{fullTimeLabel(event.ended_at)}</dd></div>
                <div><dt>时长</dt><dd>{durationLabel(event.duration_ms)}</dd></div>
                <div><dt>录像编号</dt><dd className="mono">#{recording.id}</dd></div>
                <div><dt>复核标记</dt><dd>{event.review_reasons?.length ? event.review_reasons.join("、") : "无"}</dd></div>
              </dl>
            </section>
          </>
        )}
      </main>
      <BottomNav />
    </div>
  );
}

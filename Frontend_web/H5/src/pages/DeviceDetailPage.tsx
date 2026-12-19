import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import {
  Camera as CameraIcon, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Cloud,
  Crosshair, Expand, HardDrive, Mic, MicOff, Pause, Play, Video, VideoOff,
} from "lucide-react";
import { getCamera, listAlarms, listEvents } from "../api/client";
import type { AlarmMessage, Camera, StationEvent } from "../api/types";
import { EvidenceFrame } from "../components/EvidenceFrame";
import { LivePreview } from "../components/LivePreview";
import { StationTwin, type TwinSeek } from "../components/StationTwin";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner, StatusPill, Tag } from "../components/ui";
import { OBSERVATION_LABEL, clockLabel, eventTypeLabel, offsetLabel, rangeLabel, timeLabel } from "../format";
import { useLoad } from "../hooks";
import { useStation } from "../station";

export default function DeviceDetailPage() {
  const { cameraId = "" } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { station } = useStation();
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [talking, setTalking] = useState(false);
  const [recording, setRecording] = useState(false);
  const [flash, setFlash] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const initialT = Number(params.get("t"));
  const [scrubMs, setScrubMs] = useState<number | null>(Number.isFinite(initialT) && initialT > 0 ? initialT : null);
  const [twinPlaying, setTwinPlaying] = useState(true);
  const twinEvent = params.get("event");
  const playerRef = useRef<HTMLDivElement | null>(null);
  const talkStart = useRef(0);

  const detail = useLoad<Camera>((signal) => getCamera(cameraId, signal), [cameraId]);
  const camera = detail.data;
  const recordings = camera ? (station.data?.recordingsByCamera.get(camera.camera_id) ?? []) : [];
  const mainRecording = recordings[0];
  const duration = mainRecording?.duration_ms ?? 840000;

  const eventsLoad = useLoad<StationEvent[]>(camera && mainRecording ? async (signal) => {
    const zones = camera.zones;
    const results = await Promise.all(zones.map((zone) => listEvents({
      recording_id: mainRecording.recording_id, camera_id: camera.camera_id, zone_id: zone.zone_id,
      start_offset_ms: 0, end_offset_ms: mainRecording.duration_ms,
    }, signal)));
    return results.flatMap((r) => r.events).sort((a, b) => a.start_offset_ms - b.start_offset_ms);
  } : null, [cameraId, mainRecording?.recording_id]);

  const alarmsLoad = useLoad<AlarmMessage[]>((signal) => listAlarms(signal), [cameraId]);
  const alarms = (alarmsLoad.data ?? []).filter((a) => a.camera_id === cameraId);
  const events = eventsLoad.data ?? [];
  const scrubValue = scrubMs == null ? null : Math.max(0, Math.min(duration, scrubMs));
  const twinSeek = useMemo<TwinSeek | null>(
    () => (scrubValue == null ? null : { ms: scrubValue, startedAt: mainRecording?.started_at ?? null }),
    [scrubValue, mainRecording?.started_at],
  );
  const scrubTo = (ms: number) => {
    setScrubMs(ms);
    setTwinPlaying(false);
  };

  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), 2400);
    return () => clearTimeout(id);
  }, [toast]);

  const frameAt = useMemo(() => {
    if (scrubMs == null || !events.length) return null;
    let best: { event: StationEvent; offset: number } | null = null;
    for (const e of events) {
      for (const id of e.evidence_ids) {
        const off = e.start_offset_ms;
        if (!best || Math.abs(off - scrubMs) < Math.abs(best.offset - scrubMs)) best = { event: e, offset: off };
      }
    }
    return best;
  }, [scrubMs, events]);

  const movePan = (dx: number, dy: number) =>
    setPan((p) => ({ x: Math.max(-1, Math.min(1, p.x + dx)), y: Math.max(-1, Math.min(1, p.y + dy)) }));

  const snapshot = () => {
    setFlash(true);
    setTimeout(() => setFlash(false), 260);
    setToast("已抓拍当前画面,真实接入后将保存至相册");
  };
  const toggleTalk = () => {
    if (!talking) { talkStart.current = Date.now(); setTalking(true); setToast("开始双向语音"); }
    else { setTalking(false); setToast("语音结束"); }
  };
  const toggleRecord = () => {
    setRecording((v) => !v);
    setToast(recording ? "已停止本地录像" : "开始本地录像");
  };
  const fullscreen = () => {
    const el = playerRef.current;
    if (!el) return;
    if (document.fullscreenElement) void document.exitFullscreen();
    else void el.requestFullscreen?.().catch(() => setToast("全屏不可用"));
  };
  const talkSeconds = talking ? Math.floor((Date.now() - talkStart.current) / 1000) : 0;

  return (
    <div className="page page--plain">
      <div className="ambient" aria-hidden />
      <header className="sub-header">
        <IconButton label="返回" onClick={() => navigate("/")}><ChevronLeft size={24} /></IconButton>
        <h1>{camera?.name ?? "设备详情"}</h1>
        {camera && <StatusPill online={camera.online} />}
      </header>

      <main className="page__content">
        {detail.error ? (
          <div className="card"><ErrorState error={detail.error} title="设备读取失败" onRetry={detail.reload} /></div>
        ) : !camera ? (
          <div className="card"><Spinner label="正在读取设备…" /></div>
        ) : (
          <>
            <section className="player-wrap" ref={playerRef}>
              <LivePreview camera={camera} panX={pan.x} panY={pan.y} playing={camera.online === "online"} className="player" />
              <div className="player__topbar">
                <span>{camera.name}</span>
                <span className="mono">{clockLabel(camera.last_seen_at) || "实时"}</span>
              </div>
              {flash && <div className="player__flash" aria-hidden />}
              {talking && <span className="player__talk mono">通话中 {offsetLabel(talkSeconds * 1000)}</span>}
              {recording && <span className="player__rec"><span className="rec-dot" />REC</span>}
            </section>

            <section className="control-bar" aria-label="设备控制">
              <button type="button" className={"control-btn" + (talking ? " is-active" : "")} onClick={toggleTalk} disabled={camera.online !== "online"}>
                {talking ? <Mic size={20} /> : <MicOff size={20} />}<span>语音</span>
              </button>
              <button type="button" className={"control-btn" + (recording ? " is-active" : "")} onClick={toggleRecord} disabled={camera.online !== "online"}>
                {recording ? <VideoOff size={20} /> : <Video size={20} />}<span>录像</span>
              </button>
              <button type="button" className="control-btn" onClick={snapshot} disabled={camera.online !== "online"}>
                <CameraIcon size={20} /><span>抓拍</span>
              </button>
              <button type="button" className="control-btn" onClick={fullscreen}>
                <Expand size={20} /><span>全屏</span>
              </button>
            </section>

            {camera.ptz && (
              <section className="card ptz-card" aria-label="云台控制">
                <div className="ptz-card__head">
                  <h3>云台 PTZ</h3>
                  <button type="button" className="text-button" onClick={() => setPan({ x: 0, y: 0 })}>
                    <Crosshair size={14} aria-hidden /> 复位
                  </button>
                </div>
                <div className="ptz-pad">
                  <span />
                  <IconButton label="向上" onClick={() => movePan(0, -1)} disabled={camera.online !== "online"}><ChevronUp size={20} /></IconButton>
                  <span />
                  <IconButton label="向左" onClick={() => movePan(-1, 0)} disabled={camera.online !== "online"}><ChevronLeft size={20} /></IconButton>
                  <span className="ptz-pad__core mono">{pan.x.toFixed(1)},{pan.y.toFixed(1)}</span>
                  <IconButton label="向右" onClick={() => movePan(1, 0)} disabled={camera.online !== "online"}><ChevronRight size={20} /></IconButton>
                  <span />
                  <IconButton label="向下" onClick={() => movePan(0, 1)} disabled={camera.online !== "online"}><ChevronDown size={20} /></IconButton>
                  <span />
                </div>
                <p className="sheet-note">拖动方向键改变预览视场;接入后映射为云台电机步进。</p>
              </section>
            )}

            <section className="card video-view" aria-label="视频查看">
              <div className="card__head-row">
                <h3 className="card__title">视频查看</h3>
                <div className="video-view__tools">
                  <button type="button" className={"video-view__play" + (twinPlaying ? " is-on" : "")}
                    aria-label={twinPlaying ? "暂停孪生动画" : "播放孪生动画"} aria-pressed={twinPlaying}
                    onClick={() => setTwinPlaying((v) => !v)}>
                    {twinPlaying ? <Pause size={13} aria-hidden /> : <Play size={13} aria-hidden />}
                    {twinPlaying ? "暂停" : "播放"}
                  </button>
                  <Tag tone={mainRecording ? "blue" : "gray"}>{mainRecording ? `时长 ${rangeLabel(0, duration)}` : "无录像"}</Tag>
                </div>
              </div>
              <StationTwin eventId={twinEvent} seek={twinSeek} playing={twinPlaying} className="video-view__stage" />
              {mainRecording ? (
                <>
                  <div className="play-scrub">
                    <input type="range" className="scrubber" min={0} max={duration} step={1000}
                      value={scrubValue ?? 0} aria-label="播放进度"
                      onChange={(e) => scrubTo(Number(e.target.value))} />
                    {events.map((e) => (
                      <button key={e.event_id} type="button"
                        className={"play-tick " + (e.observation_status === "candidate" ? "is-candidate" : "is-observed")}
                        style={{ left: `${duration ? (e.start_offset_ms / duration) * 100 : 0}%` }}
                        aria-label={`${eventTypeLabel(e.event_type)} ${rangeLabel(e.start_offset_ms, e.end_offset_ms)}`}
                        title={`${eventTypeLabel(e.event_type)} · ${rangeLabel(e.start_offset_ms, e.end_offset_ms)}`}
                        onClick={() => scrubTo(e.start_offset_ms)} />
                    ))}
                  </div>
                  <div className="scrubber__labels mono">
                    <span>{offsetLabel(scrubValue ?? 0)}</span>
                    <span>{rangeLabel(0, duration)}</span>
                  </div>
                  {frameAt && scrubMs != null ? (
                    <button type="button" className="frame-jump"
                      onClick={() => navigate(`/events/${encodeURIComponent(frameAt.event.event_id)}?recording=${encodeURIComponent(mainRecording.recording_id)}`)}>
                      <span className="frame-jump__label">最近关键帧 · {offsetLabel(frameAt.event.start_offset_ms)}</span>
                      <FramesStrip event={frameAt.event} />
                    </button>
                  ) : (
                    <p className="sheet-note">拖动时间轴定位关键帧，孪生画面同步跟随。</p>
                  )}
                </>
              ) : (
                <p className="sheet-note">该镜头暂无已发布录像，仍可查看孪生动画。</p>
              )}
            </section>

            <section className="card" aria-label="报警消息">
              <h3 className="card__title">报警消息</h3>
              {alarms.length === 0 ? (
                <EmptyState title="暂无报警" detail="该设备近期没有报警消息。" />
              ) : (
                <ul className="alarm-list">
                  {alarms.map((alarm) => (
                    <li key={alarm.message_id}>
                      <button type="button" className="alarm-item"
                        onClick={() => alarm.event_id && navigate(`/events/${encodeURIComponent(alarm.event_id)}?recording=${encodeURIComponent(mainRecording?.recording_id ?? "")}`)}>
                        <span className={"alarm-item__dot alarm-item__dot--" + alarm.level} aria-hidden />
                        <span className="alarm-item__body">
                          <strong>{alarm.title}</strong>
                          <small>{alarm.detail}</small>
                          <small className="muted">{timeLabel(alarm.created_at)}</small>
                        </span>
                        {alarm.event_id && <ChevronRight size={16} aria-hidden />}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="entry-row">
              <div className="mini-stat">
                <HardDrive size={18} aria-hidden />
                <strong>{camera.storage_pct}%</strong>
                <small>本地存储</small>
                <span className="mini-stat__bar"><i style={{ width: `${camera.storage_pct}%` }} /></span>
              </div>
              <button type="button" className="mini-stat mini-stat--button"
                onClick={() => setToast("云存储:画面一动就录,自动安全存云端")}>
                <Cloud size={18} aria-hidden />
                <strong>云存储</strong>
                <ChevronRight size={16} aria-hidden className="mini-stat__chev" />
                <small>偷不走·砸不烂·不怕丢失</small>
              </button>
            </section>

            <section className="card" aria-label="设备信息">
              <h3 className="card__title">设备信息</h3>
              <dl className="info-grid">
                <div><dt>设备编号</dt><dd className="mono">{camera.camera_id}</dd></div>
                <div><dt>型号 / 固件</dt><dd>{camera.model} · {camera.firmware}</dd></div>
                <div><dt>局域网地址</dt><dd className="mono">{camera.ip}</dd></div>
                <div><dt>无线信号</dt><dd>{camera.signal_dbm == null ? "—" : `${camera.signal_dbm} dBm`}</dd></div>
                <div><dt>区域配置</dt><dd>{camera.zones.map((z) => z.name ?? z.zone_id).join(" · ") || "未配置"}</dd></div>
                <div><dt>最后在线</dt><dd>{camera.last_seen_at ? timeLabel(camera.last_seen_at) : "接入中"}</dd></div>
              </dl>
              {events.length > 0 && (
                <button type="button" className="btn btn--primary btn--block"
                  onClick={() => navigate(`/events?recording=${encodeURIComponent(mainRecording!.recording_id)}`)}>
                  查看该录像的 {events.length} 条事件
                </button>
              )}
            </section>
          </>
        )}
      </main>

      <BottomNav />
      {toast && <div className="toast" role="status">{toast}</div>}
      <span className="sr-only">{OBSERVATION_LABEL.observed}{eventTypeLabel("dwell")}</span>
    </div>
  );
}

function FramesStrip({ event }: { event: StationEvent }) {
  return (
    <span className="frames-strip">
      {event.evidence_ids.slice(0, 3).map((id, i) => (
        <EvidenceFrame key={id} evidence={{
          evidence_id: id, event_id: event.event_id,
          offset_ms: event.start_offset_ms + i * 1800,
          media_status: "available", media_url: null, label: null,
        }} className="frames-strip__frame" />
      ))}
    </span>
  );
}

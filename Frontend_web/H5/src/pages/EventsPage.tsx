import { useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { ChevronRight, Film, RefreshCw } from "lucide-react";
import { listEvents } from "../api/client";
import type { EventList, Recording, Zone } from "../api/types";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner, Tag } from "../components/ui";
import { DETECTION_LABEL, OBSERVATION_LABEL, SOURCE_LABEL, eventTypeLabel, rangeLabel, timeLabel } from "../format";
import { useLoad } from "../hooks";
import { cameraName, useStation } from "../station";

interface ZoneResult { zone: Zone; result: EventList }

export default function EventsPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { station, mode } = useStation();
  const data = station.data;
  const recordings = data?.recordings ?? [];
  const selectedId = params.get("recording");
  const recording: Recording | undefined =
    recordings.find((r) => r.recording_id === selectedId) ?? recordings[0];
  const camera = recording ? data?.cameras.find((c) => c.camera_id === recording.camera_id) : undefined;
  const zones = camera?.zones ?? [];
  const typeFilter = params.get("type") ?? "all";
  const zoneFilter = params.get("zone") ?? "all";

  const timeline = useLoad<ZoneResult[]>(recording && zones.length ? async (signal) => Promise.all(
    zones.map(async (zone) => ({
      zone,
      result: await listEvents({
        recording_id: recording.recording_id, camera_id: recording.camera_id, zone_id: zone.zone_id,
        start_offset_ms: 0, end_offset_ms: recording.duration_ms,
      }, signal),
    })),
  ) : null, [recording?.recording_id, zones.map((z) => z.zone_id).join(","), mode]);

  const select = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null) next.delete(key); else next.set(key, value);
    setParams(next, { replace: true });
  };

  const allEvents = (timeline.data ?? []).flatMap(({ result }) => result.events);
  const events = allEvents
    .filter((e) => (typeFilter === "all" || e.event_type === typeFilter))
    .filter((e) => (zoneFilter === "all" || e.zone_id === zoneFilter))
    .sort((a, b) => a.start_offset_ms - b.start_offset_ms || a.event_id.localeCompare(b.event_id));
  const types = [...new Set(allEvents.map((e) => e.event_type))];

  return (
    <div className="page">
      <div className="ambient" aria-hidden />
      <header className="tab-header">
        <h1>事件</h1>
        <IconButton label="刷新" className="glass-btn"
          onClick={() => { station.reload(); timeline.reload(); }}>
          <RefreshCw size={19} />
        </IconButton>
      </header>
      <main className="page__content">
        <p className="notice">这里显示后端发布的区域事件;摄像头 SDK 原始记录与原片回放需 App 端能力,H5 以关键帧为准。</p>
        {station.error ? (
          <div className="card"><ErrorState error={station.error} title="事件加载失败" onRetry={station.reload} /></div>
        ) : !data ? (
          <div className="card"><Spinner label="正在读取录像…" /></div>
        ) : !recording ? (
          <div className="card"><EmptyState title="暂无已发布录像" detail="录像解析并发布后即可查看事件。" /></div>
        ) : (
          <>
            <section className="card recording-picker">
              <label className="field">
                <span className="field__label"><Film size={15} aria-hidden />录像</span>
                <select value={recording.recording_id} onChange={(e) => select("recording", e.target.value)}>
                  {recordings.map((item) => (
                    <option key={item.recording_id} value={item.recording_id}>
                      {cameraName(data, item.camera_id)} · {timeLabel(item.created_at)} · {SOURCE_LABEL[item.source_mode]}
                    </option>
                  ))}
                </select>
              </label>
              <div className="tag-row">
                <Tag tone={recording.source_mode === "mock" ? "amber" : "blue"}>{SOURCE_LABEL[recording.source_mode]}</Tag>
                <Tag>时长 {rangeLabel(0, recording.duration_ms)}</Tag>
                <Tag tone={recording.started_at ? "neutral" : "gray"}>
                  {recording.started_at ? `起点 ${timeLabel(recording.started_at)}` : "真实时钟未校准"}
                </Tag>
              </div>
            </section>

            {zones.length > 1 && (
              <div className="chip-row" role="tablist" aria-label="区域">
                {["all", ...zones.map((z) => z.zone_id)].map((zoneId) => (
                  <button key={zoneId} type="button" role="tab" aria-selected={zoneFilter === zoneId}
                    className={"chip" + (zoneFilter === zoneId ? " is-active" : "")}
                    onClick={() => select("zone", zoneId === "all" ? null : zoneId)}>
                    {zoneId === "all" ? "全部区域" : (zones.find((z) => z.zone_id === zoneId)?.name ?? zoneId)}
                  </button>
                ))}
              </div>
            )}
            {types.length > 0 && (
              <div className="chip-row" role="tablist" aria-label="事件类型">
                {["all", ...types].map((type) => (
                  <button key={type} type="button" role="tab" aria-selected={typeFilter === type}
                    className={"chip" + (typeFilter === type ? " is-active" : "")}
                    onClick={() => select("type", type === "all" ? null : type)}>
                    {type === "all" ? "全部" : eventTypeLabel(type)}
                  </button>
                ))}
              </div>
            )}

            {zones.length === 0 ? (
              <div className="card"><EmptyState title="该镜头尚未配置区域" detail="暂无区域事件;配置区域后可查询。" /></div>
            ) : timeline.error ? (
              <div className="card"><ErrorState error={timeline.error} title="事件加载失败" onRetry={timeline.reload} /></div>
            ) : !timeline.data ? (
              <div className="card"><Spinner label="正在读取事件时间线…" /></div>
            ) : (
              <>
                <div className="zone-coverage">
                  {timeline.data.map(({ zone, result }) => (
                    <div key={zone.zone_id} className="zone-coverage__item">
                      <span>{zone.name ?? zone.zone_id}</span>
                      <Tag tone={result.query_status === "matched" ? "blue" : "gray"}>
                        {result.query_status === "matched" ? `${result.events.length} 条事件`
                          : result.query_status === "no_detections" ? "覆盖内零事件" : "超出录像范围"}
                      </Tag>
                    </div>
                  ))}
                </div>
                {events.length === 0 ? (
                  <div className="card"><EmptyState title="没有符合条件的事件" detail="所选录像与区域在覆盖范围内没有检测到事件。" /></div>
                ) : (
                  <ol className="timeline" aria-label="事件时间线">
                    {events.map((event) => (
                      <li key={event.event_id}>
                        <button type="button" className="timeline__item"
                          onClick={() => navigate(`/events/${encodeURIComponent(event.event_id)}?recording=${encodeURIComponent(recording.recording_id)}`)}>
                          <span className="timeline__rail" aria-hidden><i /></span>
                          <span className="timeline__body">
                            <span className="timeline__head">
                              <span className="timeline__title">{eventTypeLabel(event.event_type)}</span>
                              <span className="timeline__time mono">{rangeLabel(event.start_offset_ms, event.end_offset_ms)}</span>
                            </span>
                            <span className="timeline__sub">
                              {zoneNameOf(zones, event.zone_id)} · {event.evidence_ids.length} 张关键帧
                              {event.shelf_level != null ? ` · 第 ${event.shelf_level} 层` : ""}
                              {event.person_id ? ` · ${event.person_id}` : ""}
                            </span>
                            {event.summary && <span className="timeline__summary">{event.summary}</span>}
                            <span className="tag-row">
                              <Tag tone={event.observation_status === "candidate" ? "amber" : "green"}>{OBSERVATION_LABEL[event.observation_status]}</Tag>
                              <Tag tone={event.detection_source === "mock" ? "amber" : "neutral"}>{DETECTION_LABEL[event.detection_source]}</Tag>
                            </span>
                          </span>
                          <ChevronRight size={17} className="timeline__chevron" aria-hidden />
                        </button>
                      </li>
                    ))}
                  </ol>
                )}
              </>
            )}
          </>
        )}
      </main>
      <BottomNav />
    </div>
  );
}

function zoneNameOf(zones: Zone[], zoneId: string): string {
  const zone = zones.find((z) => z.zone_id === zoneId);
  return zone?.name ? `${zone.name}` : zoneId;
}

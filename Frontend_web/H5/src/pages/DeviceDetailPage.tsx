import { useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { Pause, Play } from "lucide-react";
import {
  getMonitorEvent, seekSecondsForEvent, type MonitorEvent, type MonitorEventDetail,
} from "../api/monitor";
import { CameraPreview } from "../components/CameraPreview";
import { EventRow } from "../components/EventRow";
import { StationTwin, type TwinSeek } from "../components/StationTwin";
import { BottomNav, EmptyState, ErrorState, Spinner, SubHeader, Tag } from "../components/ui";
import { actionLabel } from "../format";
import { useEventFeed, useLoad } from "../hooks";
import { cameraDef, isCameraRole, STATION_CAMERAS } from "../station";

export default function DeviceDetailPage() {
  const navigate = useNavigate();
  const params = useParams();
  const [searchParams] = useSearchParams();
  const roleParam = params.role ?? params.cameraId ?? "";
  const valid = isCameraRole(roleParam);
  const role = valid ? roleParam : "door";
  const def = cameraDef(role);
  const [twinPlaying, setTwinPlaying] = useState(true);
  const feed = useEventFeed(role);

  const twinEvent = searchParams.get("event");
  const twinDetail = useLoad<MonitorEventDetail>(
    twinEvent && /^\d+$/.test(twinEvent) ? (signal) => getMonitorEvent(twinEvent, signal) : null,
    [twinEvent],
  );
  const twinSeek = useMemo<TwinSeek | null>(() => {
    if (!twinDetail.data) return null;
    return {
      ms: Math.round((seekSecondsForEvent(twinDetail.data) ?? 0) * 1000),
      startedAt: twinDetail.data.recording.started_at,
    };
  }, [twinDetail.data]);

  const openEvent = (event: MonitorEvent) => navigate(`/events/${event.id}`);

  if (!valid) {
    return (
      <div className="page page--plain">
        <div className="ambient" aria-hidden />
        <SubHeader title="机位详情" back="/" />
        <main className="page__content">
          <div className="card">
            <EmptyState title="未知机位" detail={`“${roleParam}”不是本站的固定机位（门口 / 货架）。`} />
          </div>
          <div className="feed-more">
            {STATION_CAMERAS.map((cam) => (
              <button key={cam.key} type="button" className="btn btn--ghost"
                onClick={() => navigate(`/devices/${cam.key}`, { replace: true })}>
                {cam.name}机位
              </button>
            ))}
          </div>
        </main>
        <BottomNav />
      </div>
    );
  }

  return (
    <div className="page page--plain">
      <div className="ambient" aria-hidden />
      <SubHeader title={`${def.name}机位`} back="/" />
      <main className="page__content">
        <section aria-label={`${def.name}预览`}>
          <CameraPreview role={role} className="player-preview" />
          <p className="sheet-note">{def.description} · 循环预览片段,仅供查看现场环境;事件证据以事件详情的录像为准。</p>
        </section>

        <section className="card video-view" aria-label="数字孪生视频查看">
          <div className="card__head-row">
            <h3 className="card__title">视频查看 · 数字孪生</h3>
            <div className="video-view__tools">
              <button type="button" className={"video-view__play" + (twinPlaying ? " is-on" : "")}
                aria-label={twinPlaying ? "暂停孪生动画" : "播放孪生动画"} aria-pressed={twinPlaying}
                onClick={() => setTwinPlaying((v) => !v)}>
                {twinPlaying ? <Pause size={13} aria-hidden /> : <Play size={13} aria-hidden />}
                {twinPlaying ? "暂停" : "播放"}
              </button>
              <Tag tone="blue">后端数据</Tag>
            </div>
          </div>
          <StationTwin eventId={twinEvent} seek={twinSeek} playing={twinPlaying} className="video-view__stage" />
          <p className="sheet-note">孪生只读取后端事件;尚无事件时显示空状态,不会回退到演示数据。</p>
        </section>

        <section className="card" aria-label="本机位事件">
          <div className="card__head-row">
            <h3 className="card__title">本机位事件</h3>
            <Tag>{feed.items.length} 条已加载</Tag>
          </div>
          {feed.loading && feed.items.length === 0 ? (
            <Spinner label={`正在读取${def.name}事件…`} />
          ) : feed.error && feed.items.length === 0 ? (
            <ErrorState error={feed.error} title="事件加载失败" onRetry={feed.reload} />
          ) : feed.items.length === 0 ? (
            <EmptyState title={`暂无${def.name}事件`} detail="该机位归类动作暂无记录。" />
          ) : (
            <>
              <ol className="timeline">
                {feed.items.map((event) => (
                  <EventRow key={event.id} event={event} onOpen={openEvent} />
                ))}
              </ol>
              {feed.error && (
                <p className="sheet-note" role="alert">
                  继续加载失败,已加载结果保留。{" "}
                  <button type="button" className="text-button" onClick={feed.loadMore}>重试</button>
                </p>
              )}
              {feed.hasMore ? (
                <div className="feed-more">
                  <button type="button" className="btn btn--ghost" disabled={feed.loadingMore} onClick={feed.loadMore}>
                    {feed.loadingMore ? "加载中…" : "加载更多"}
                  </button>
                </div>
              ) : (
                <p className="sheet-note">已显示全部事件。</p>
              )}
            </>
          )}
        </section>

        <section className="card" aria-label="机位说明">
          <h3 className="card__title">机位说明</h3>
          <dl className="info-grid">
            <div><dt>机位</dt><dd>{def.name}（{def.description}）</dd></div>
            <div><dt>归类动作</dt><dd>{def.actions.map(actionLabel).join("、")}</dd></div>
            <div><dt>原始编号</dt><dd>每条事件保留边缘上报的 camera_id,可在事件详情核查。</dd></div>
          </dl>
        </section>
      </main>
      <BottomNav />
    </div>
  );
}

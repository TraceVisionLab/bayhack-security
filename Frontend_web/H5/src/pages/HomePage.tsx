import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import {
  Bell, BellOff, Box, ChevronDown, ChevronRight, Menu, MessageSquareText,
  Play, RefreshCw, ScanSearch,
} from "lucide-react";
import { listAlarms } from "../api/client";
import type { Camera } from "../api/types";
import { EvidenceFrame } from "../components/EvidenceFrame";
import { LivePreview } from "../components/LivePreview";
import { BottomNav, EmptyState, ErrorState, IconButton, Sheet, Spinner, StatusPill, Tag } from "../components/ui";
import { ONLINE_LABEL, timeLabel } from "../format";
import { useLoad, useLocalPreference, useNow, useTilt } from "../hooks";
import { groupName, useStation } from "../station";

type Overlay = "sites" | "mute" | "menu" | "preview" | null;
const FOREVER = Number.MAX_SAFE_INTEGER;

export default function HomePage() {
  const navigate = useNavigate();
  const { station, mode } = useStation();
  const [site, setSite] = useLocalPreference<string>("bayhack.site", "全部站点");
  const [mutes, setMutes] = useLocalPreference<Record<string, number>>("bayhack.mutes", {});
  const [overlay, setOverlay] = useState<Overlay>(null);
  const now = useNow(1000);
  const mutedUntil = mutes[site] ?? 0;
  const muted = mutedUntil > now;
  const alarms = useLoad((signal) => listAlarms(signal), [mode]);
  const unread = (alarms.data ?? []).filter((a) => !a.read).length;

  const data = station.data;
  const groups = useMemo(() => {
    if (!data) return [];
    const visible = site === "全部站点" ? data.groups : data.groups.filter((g) => g.name === site);
    return visible
      .map((group) => ({
        group,
        cameras: data.cameras.filter((c) => c.group_id === group.group_id),
      }))
      .filter((entry) => entry.cameras.length > 0);
  }, [data, site]);

  const onlineCount = data?.cameras.filter((c) => c.online === "online").length ?? 0;
  const totalCount = data?.cameras.length ?? 0;
  const eventCount = data?.recordings.length ?? 0;

  const setMute = (key: string, until: number) => {
    setMutes({ ...mutes, [key]: until });
    setOverlay(null);
  };
  const close = () => setOverlay(null);

  return (
    <div className="page">
      <div className="ambient" aria-hidden />
      <header className="home-header">
        <button type="button" className="brand-mark" onClick={() => setOverlay("sites")} aria-haspopup="dialog" aria-label="切换站点">
          <span className="brand-mark__shield">
            <svg viewBox="0 0 32 32" width="20" height="20" aria-hidden>
              <path fill="#eaf4ff" d="M16 2l10 6v8c0 7-4.5 11.5-10 14C10.5 27.5 6 23 6 16V8z" opacity="0.95" />
              <circle cx="16" cy="15" r="4.5" fill="#0a2547" />
            </svg>
          </span>
          <span className="brand-mark__text">
            <strong>BayHack</strong>
            <small>SECURITY</small>
          </span>
          <ChevronDown size={16} aria-hidden />
        </button>
        <div className="home-header__actions">
          <IconButton label={muted ? "恢复通知" : "静音通知"} className="glass-btn"
            onClick={() => (muted ? setMute(site, 0) : setOverlay("mute"))}>
            {muted ? <BellOff size={20} className="text-amber" /> : <Bell size={20} />}
            {unread > 0 && !muted && <span className="badge-dot" aria-label={`${unread} 条未读`} />}
          </IconButton>
          <IconButton label="消息中心" className="glass-btn" onClick={() => navigate("/messages")}>
            <MessageSquareText size={20} />
            {unread > 0 && <span className="badge-dot" aria-label={`${unread} 条未读`} />}
          </IconButton>
        </div>
      </header>

      {muted && (
        <p className="mute-note" role="status">
          {mutedUntil === FOREVER ? "通知已静音,直到重新打开" : `通知静音至 ${timeLabel(new Date(mutedUntil).toISOString())}`}
        </p>
      )}

      <main className="page__content">
        <section className="hero-stats" aria-label="安防态势">
          <div className="hero-stats__main">
            <span className="hero-stats__label">站点态势 · {site}</span>
            <div className="hero-stats__numbers">
              <span><strong>{onlineCount}</strong><small>在线</small></span>
              <span className="hero-stats__sep" aria-hidden />
              <span><strong>{totalCount - onlineCount}</strong><small>离线</small></span>
              <span className="hero-stats__sep" aria-hidden />
              <span><strong>{unread}</strong><small>未读报警</small></span>
            </div>
            <span className="hero-stats__ring" style={{ "--pct": `${totalCount ? (onlineCount / totalCount) * 100 : 0}%` } as React.CSSProperties} aria-hidden />
          </div>
          <button type="button" className="hero-entry" onClick={() => setOverlay("preview")}>
            <span className="hero-entry__icon"><Play size={16} fill="currentColor" /></span>
            <span><strong>多画面预览</strong><small>{totalCount} 路镜头</small></span>
            <ChevronRight size={16} aria-hidden />
          </button>
        </section>

        <div className="entry-row">
          <button type="button" className="entry-card entry-card--ai" onClick={() => navigate("/trace")}>
            <ScanSearch size={20} aria-hidden />
            <span><strong>AI 追溯</strong><small>选择录像,查询人物与证据</small></span>
            <ChevronRight size={16} aria-hidden />
          </button>
          <TwinEntry />
        </div>

        <div className="section-title">
          <h2>全部设备</h2>
          <IconButton label="设备列表菜单" className="glass-btn" onClick={() => setOverlay("menu")}><Menu size={20} /></IconButton>
        </div>

        {station.error ? (
          <div className="card"><ErrorState error={station.error} title="暂时无法获取设备数据" onRetry={station.reload} /></div>
        ) : !data ? (
          <div className="card"><Spinner label="正在连接设备网关…" /></div>
        ) : groups.length === 0 ? (
          <div className="card"><EmptyState title="暂无设备" detail="该站点下还没有接入摄像头。" /></div>
        ) : (
          groups.map(({ group, cameras }) => (
            <section key={group.group_id} className="device-group" aria-label={group.name}>
              <div className="device-group__head">
                <h3>{group.name}</h3>
                <Tag tone="amber">{cameras.length} 台</Tag>
              </div>
              {cameras.map((camera) => <CameraCard key={camera.camera_id} camera={camera} />)}
            </section>
          ))
        )}
        <p className="page-footnote">
          {mode === "mock" ? "当前为演示数据(mock 模式),接入后端后自动切换为真实设备流。" : "已连接后端服务 · /api/v1"}
          {" · "}共 {totalCount} 台设备
        </p>
      </main>
      <BottomNav />

      {overlay === "sites" && (
        <Sheet title="选择站点" onClose={close}>
          <div className="option-list">
            {["全部站点", ...(data?.groups.map((g) => g.name) ?? [])].map((name) => (
              <button key={name} type="button" className={"option" + (name === site ? " is-selected" : "")}
                onClick={() => { setSite(name); close(); }}>
                {name}
              </button>
            ))}
          </div>
          <p className="sheet-note">站点仅用于本机界面分组,切换不影响后端数据范围。</p>
        </Sheet>
      )}
      {overlay === "mute" && (
        <Sheet title="关闭通知" onClose={close}>
          <div className="option-list">
            <button type="button" className="option" onClick={() => setMute(site, Date.now() + 30 * 60 * 1000)}>30 分钟</button>
            <button type="button" className="option" onClick={() => setMute(site, Date.now() + 60 * 60 * 1000)}>1 小时</button>
            <button type="button" className="option" onClick={() => setMute(site, FOREVER)}>直到我重新打开它</button>
            <button type="button" className="option option--muted" onClick={close}>取消</button>
          </div>
          <p className="sheet-note">仅保存本机偏好,不修改摄像头报警配置。</p>
        </Sheet>
      )}
      {overlay === "menu" && (
        <Sheet title="设备列表" onClose={close}>
          <div className="option-list">
            <button type="button" className="option" onClick={() => { station.reload(); close(); }}>
              <RefreshCw size={16} aria-hidden /> 刷新设备状态
            </button>
            <button type="button" className="option" onClick={() => setOverlay("preview")}>查看多画面</button>
            <button type="button" className="option" onClick={() => navigate("/messages")}>
              消息中心{unread > 0 ? <Tag tone="red">{unread} 未读</Tag> : null}
            </button>
            <button type="button" className="option" onClick={() => navigate("/twin")}>打开驿站数字孪生</button>
            <button type="button" className="option" onClick={() => navigate("/profile")}>审核记录</button>
          </div>
          <p className="sheet-note">
            当前 {onlineCount}/{totalCount} 台在线 · 最近事件 {eventCount} 条已索引。
          </p>
        </Sheet>
      )}
      {overlay === "preview" && (
        <Sheet title="多画面预览" onClose={close} tall>
          {!data ? <Spinner label="正在加载镜头…" /> : (
            <div className="preview-grid">
              {data.cameras.map((camera) => (
                <button key={camera.camera_id} type="button" className="preview-tile"
                  onClick={() => { close(); navigate(`/devices/${encodeURIComponent(camera.camera_id)}`); }}>
                  <LivePreview camera={camera} showHud={false} className="preview-tile__media" />
                  <span className="preview-tile__label">
                    {camera.name}
                    <small>{ONLINE_LABEL[camera.online]} · {camera.model}</small>
                  </span>
                </button>
              ))}
            </div>
          )}
        </Sheet>
      )}
    </div>
  );
}

function TwinEntry() {
  const navigate = useNavigate();
  const tilt = useTilt<HTMLButtonElement>(9);
  return (
    <button type="button" className="entry-card entry-card--twin tilt" {...tilt}
      onClick={() => navigate("/twin")} aria-label="打开驿站数字孪生 3D">
      <span className="entry-card__cube" aria-hidden>
        <Box size={20} />
      </span>
      <span><strong>数字孪生</strong><small>3D 还原现场 · 摄像头视锥</small></span>
      <span className="tilt__shine" aria-hidden />
    </button>
  );
}

function CameraCard({ camera }: { camera: Camera }) {
  const navigate = useNavigate();
  const tilt = useTilt<HTMLElement>(5);
  const recordingCount = camera.online === "online" ? 1 : 0;
  return (
    <article className="card camera-card tilt" {...tilt}>
      <div className="camera-card__head">
        <h3>{camera.name}</h3>
        <StatusPill online={camera.online} />
      </div>
      <button type="button" className="camera-card__media"
        onClick={() => navigate(`/devices/${encodeURIComponent(camera.camera_id)}`)}
        aria-label={`查看${camera.name}的实时画面与事件`}>
        <LivePreview camera={camera} className="camera-card__preview" />
        <span className="camera-card__titlebar">
          <span>{camera.camera_id}</span>
          <span>{camera.zones.length} 个区域</span>
        </span>
      </button>
      <div className="camera-card__foot">
        <span className="muted">{camera.model} · {camera.ip}</span>
        <span className="camera-card__tags">
          <Tag tone={camera.online === "online" ? "blue" : "gray"}>
            {camera.online === "online" ? `${recordingCount} 段录像进行中` : `最后在线 ${timeLabel(camera.last_seen_at)}`}
          </Tag>
          {camera.ptz && <Tag tone="silver">云台</Tag>}
        </span>
      </div>
      <span className="tilt__shine" aria-hidden />
    </article>
  );
}

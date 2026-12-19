import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import {
  Bell, BellOff, Box, ChevronDown, ChevronRight, Clock3, Eye, Menu, MessageSquareText,
  Play, RefreshCw, ScanSearch, Search,
} from "lucide-react";
import { listAlarms } from "../api/client";
import type { Camera } from "../api/types";
import { EvidenceFrame } from "../components/EvidenceFrame";
import { LivePreview } from "../components/LivePreview";
import { BrandWordmark } from "../components/BrandMark";
import { BottomNav, EmptyState, ErrorState, IconButton, Reveal, Sheet, Spinner, StatusPill, Tag } from "../components/ui";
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
  const [statusFilter, setStatusFilter] = useState<"all" | "online" | "offline">("all");
  const [keyword, setKeyword] = useState("");
  const now = useNow(1000);
  const mutedUntil = mutes[site] ?? 0;
  const muted = mutedUntil > now;
  const alarms = useLoad((signal) => listAlarms(signal), [mode]);
  const unread = (alarms.data ?? []).filter((a) => !a.read).length;

  const data = station.data;
  const groups = useMemo(() => {
    if (!data) return [];
    const query = keyword.trim().toLocaleLowerCase();
    const visible = site === "全部站点" ? data.groups : data.groups.filter((g) => g.name === site);
    return visible
      .map((group) => ({
        group,
        cameras: data.cameras.filter((c) => c.group_id === group.group_id &&
          (statusFilter === "all" || c.online === statusFilter) &&
          (!query || [c.name, c.camera_id, c.model, c.ip].some((value) => value.toLocaleLowerCase().includes(query)))),
      }))
      .filter((entry) => entry.cameras.length > 0);
  }, [data, site, statusFilter, keyword]);

  const onlineCount = data?.cameras.filter((c) => c.online === "online").length ?? 0;
  const totalCount = data?.cameras.length ?? 0;
  const eventCount = data?.recordings.length ?? 0;
  // 孪生已并入设备详情页的「视频查看」，快捷入口直接进第一台在线（或第一台）设备的详情页
  const twinCamera = data?.cameras.find((c) => c.online === "online") ?? data?.cameras[0];
  const openTwin = () => {
    if (twinCamera) navigate(`/devices/${encodeURIComponent(twinCamera.camera_id)}`);
  };

  const setMute = (key: string, until: number) => {
    setMutes({ ...mutes, [key]: until });
    setOverlay(null);
  };
  const close = () => setOverlay(null);

  return (
    <div className="page">
      <div className="ambient" aria-hidden />
      <section className="home-top" aria-label="首页工具区">
        <div className="home-top__bar">
          <BrandWordmark tone="dark" />
          <div className="home-top__actions">
            <IconButton label={muted ? "恢复通知" : "静音通知"} className="glass-btn"
              onClick={() => (muted ? setMute(site, 0) : setOverlay("mute"))}>
              {muted ? <BellOff size={19} className="text-amber" /> : <Bell size={19} />}
              {unread > 0 && !muted && <span className="badge-dot" aria-label={`${unread} 条未读`} />}
            </IconButton>
            <IconButton label="消息中心" className="glass-btn" onClick={() => navigate("/messages")}>
              <MessageSquareText size={19} />
              {unread > 0 && <span className="badge-dot" aria-label={`${unread} 条未读`} />}
            </IconButton>
          </div>
        </div>
        <label className="home-search" aria-label="搜索设备">
          <Search size={19} aria-hidden />
          <input
            type="search"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
            placeholder="搜索设备名称或序列号"
          />
        </label>
      </section>

      {muted && (
        <p className="mute-note" role="status">
          {mutedUntil === FOREVER ? "通知已静音,直到重新打开" : `通知静音至 ${timeLabel(new Date(mutedUntil).toISOString())}`}
        </p>
      )}

      <main className="page__content">
        <div className="section-title">
          <div className="section-title__main">
            <h2>全部设备</h2>
            <button type="button" className="section-title__site" onClick={() => setOverlay("sites")}>
              {site}<ChevronDown size={15} aria-hidden />
            </button>
          </div>
          <div className="section-title__tools">
            <span className="section-title__count">{onlineCount}/{totalCount} 在线</span>
            <IconButton label="设备列表菜单" className="glass-btn" onClick={() => setOverlay("menu")}><Menu size={20} /></IconButton>
          </div>
        </div>
        <div className="chip-row" role="tablist" aria-label="设备状态">
          {([["all", "全部"], ["online", "在线"], ["offline", "离线"]] as const).map(([key, label]) => (
            <button key={key} type="button" role="tab" aria-selected={statusFilter === key}
              className={"chip" + (statusFilter === key ? " is-active" : "")}
              onClick={() => setStatusFilter(key)}>
              {label}
            </button>
          ))}
        </div>

        <div className="device-actions" aria-label="设备快捷入口">
          <button type="button" className="device-action" onClick={() => setOverlay("preview")}>
            <span className="device-action__icon"><Play size={15} fill="currentColor" /></span>
            <span><strong>多画面</strong><small>{totalCount} 路镜头</small></span>
            <ChevronRight size={15} aria-hidden />
          </button>
          <button type="button" className="device-action" onClick={() => navigate("/trace")}>
            <ScanSearch size={18} aria-hidden />
            <span><strong>AI 追溯</strong><small>查询人物与证据</small></span>
            <ChevronRight size={15} aria-hidden />
          </button>
          <button type="button" className="device-action" onClick={openTwin} disabled={!twinCamera}>
            <Box size={18} aria-hidden />
            <span><strong>数字孪生</strong><small>查看现场模型</small></span>
            <ChevronRight size={15} aria-hidden />
          </button>
        </div>

        {station.error ? (
          <div className="card"><ErrorState error={station.error} title="暂时无法获取设备数据" onRetry={station.reload} /></div>
        ) : !data ? (
          <div className="card"><Spinner label="正在连接设备网关…" /></div>
        ) : groups.length === 0 ? (
          <div className="card"><EmptyState title="没有匹配的设备" detail={keyword ? `未找到“${keyword}”相关设备。` : "该站点下还没有接入摄像头。"} /></div>
        ) : (
          groups.map(({ group, cameras }) => (
            <Reveal key={group.group_id} className="reveal--group">
              <section className="device-group" aria-label={group.name}>
                <div className="device-group__head">
                  <h3>{group.name}</h3>
                  <Tag tone="amber">{cameras.length} 台</Tag>
                </div>
                {cameras.map((camera, index) => (
                  <Reveal key={camera.camera_id} className="reveal--card" delay={Math.min(index * 55, 165)}>
                    <CameraCard camera={camera} />
                  </Reveal>
                ))}
              </section>
            </Reveal>
          ))
        )}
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
            <button type="button" className="option" onClick={() => setOverlay("sites")}>
              切换站点<Tag tone="silver">{site}</Tag>
            </button>
            <button type="button" className="option" onClick={() => { station.reload(); close(); }}>
              <RefreshCw size={16} aria-hidden /> 刷新设备状态
            </button>
            <button type="button" className="option" onClick={() => setOverlay("preview")}>查看多画面</button>
            <button type="button" className="option" onClick={() => navigate("/messages")}>
              消息中心{unread > 0 ? <Tag tone="red">{unread} 未读</Tag> : null}
            </button>
            <button type="button" className="option" disabled={!twinCamera} onClick={() => { close(); openTwin(); }}>打开驿站数字孪生</button>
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
      <span className="camera-card__mediawrap">
        <button type="button" className="camera-card__media"
          onClick={() => navigate(`/devices/${encodeURIComponent(camera.camera_id)}`)}
          aria-label={`查看${camera.name}的实时画面与事件`}>
          <LivePreview camera={camera} className="camera-card__preview" />
          <span className="camera-card__titlebar">
            <span>{camera.camera_id}</span>
            <span>{camera.zones.length} 个区域</span>
          </span>
        </button>
        <span className="camera-card__quick">
          <button type="button" className="quick-act" aria-label={`查看${camera.name}实时画面`}
            onClick={() => navigate(`/devices/${encodeURIComponent(camera.camera_id)}`)}>
            <Eye size={16} />
          </button>
          <button type="button" className="quick-act" aria-label={`查看${camera.name}录像回放`}
            onClick={() => navigate(`/devices/${encodeURIComponent(camera.camera_id)}`)}>
            <Clock3 size={16} />
          </button>
          <button type="button" className="quick-act" aria-label="查看报警消息"
            onClick={() => navigate("/messages")}>
            <Bell size={16} />
          </button>
        </span>
      </span>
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

import { useState } from "react";
import { useNavigate } from "react-router";
import { BellRing, ChevronRight, MessageSquareText } from "lucide-react";
import { listAlarms } from "../api/client";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner, Tag } from "../components/ui";
import { timeLabel } from "../format";
import { useLoad } from "../hooks";
import { useStation } from "../station";

export default function MessagesPage() {
  const navigate = useNavigate();
  const { mode } = useStation();
  const [readIds, setReadIds] = useState<Set<string>>(new Set());
  const [levelFilter, setLevelFilter] = useState<"all" | "critical" | "warning" | "info" | "unread">("all");
  const alarms = useLoad((signal) => listAlarms(signal), [mode]);
  const items = alarms.data ?? [];
  const isUnread = (a: (typeof items)[number]) => !a.read && !readIds.has(a.message_id);
  const visible = items.filter((a) =>
    levelFilter === "all" ? true : levelFilter === "unread" ? isUnread(a) : a.level === levelFilter);
  const unread = items.filter(isUnread).length;

  const open = (messageId: string, eventId: string | null, cameraId: string) => {
    setReadIds((prev) => new Set(prev).add(messageId));
    if (eventId) navigate(`/events/${encodeURIComponent(eventId)}`);
    else navigate(`/devices/${encodeURIComponent(cameraId)}`);
  };

  return (
    <div className="page">
      <div className="ambient" aria-hidden />
      <header className="tab-header">
        <h1>消息中心</h1>
        <span className="header-actions">
          {unread > 0 && <Tag tone="red">{unread} 未读</Tag>}
          <IconButton label="全部已读" className="glass-btn"
            onClick={() => setReadIds(new Set(items.map((a) => a.message_id)))}>
            <BellRing size={19} />
          </IconButton>
        </span>
      </header>
      <main className="page__content">
        <p className="notice"><MessageSquareText size={15} aria-hidden /> 报警、离线与区域事件统一在这里汇总;点击条目定位到对应事件或设备。</p>
        {alarms.data && items.length > 0 && (
          <div className="chip-row" role="tablist" aria-label="消息分类">
            {([["all", "全部"], ["unread", "未读"], ["critical", "严重"], ["warning", "提醒"], ["info", "一般"]] as const).map(([key, label]) => (
              <button key={key} type="button" role="tab" aria-selected={levelFilter === key}
                className={"chip" + (levelFilter === key ? " is-active" : "")}
                onClick={() => setLevelFilter(key)}>
                {label}
              </button>
            ))}
          </div>
        )}
        {alarms.error ? (
          <div className="card"><ErrorState error={alarms.error} title="消息读取失败" onRetry={alarms.reload} /></div>
        ) : !alarms.data ? (
          <div className="card"><Spinner label="正在读取消息…" /></div>
        ) : visible.length === 0 ? (
          <div className="card"><EmptyState title={items.length === 0 ? "暂无消息" : "没有符合条件的消息"} detail={items.length === 0 ? "新的报警与事件会显示在这里。" : "换个分类看看。"} /></div>
        ) : (
          <ul className="message-list">
            {visible.map((alarm) => {
              const isRead = alarm.read || readIds.has(alarm.message_id);
              return (
                <li key={alarm.message_id}>
                  <button type="button" className={"message-item" + (isRead ? "" : " is-unread")}
                    onClick={() => open(alarm.message_id, alarm.event_id, alarm.camera_id)}>
                    <span className={"message-item__icon message-item__icon--" + alarm.level} aria-hidden>
                      <BellRing size={17} />
                    </span>
                    <span className="message-item__body">
                      <span className="message-item__head">
                        <strong>{alarm.title}</strong>
                        <time className="muted">{timeLabel(alarm.created_at)}</time>
                      </span>
                      <small>{alarm.detail}</small>
                    </span>
                    {!isRead && <span className="unread-dot" aria-label="未读" />}
                    <ChevronRight size={16} aria-hidden />
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </main>
      <BottomNav />
    </div>
  );
}

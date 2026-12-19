import { useEffect, useRef, useState, type ReactNode } from "react";
import { Film, MapPin } from "lucide-react";
import { createPortal } from "react-dom";
import { listAgentEvents, listAgentSessions } from "../api/agentClient";
import type { AgentEvent, AgentScope } from "../api/agentTypes";
import type { Page } from "../api/types";
import { timeLabel } from "../format";
import { EmptyState, ErrorState, Sheet, Spinner } from "./ui";

function PagedOptions<T>(props: {
  load: (cursor: string | undefined, signal: AbortSignal) => Promise<Page<T>>;
  children: (items: T[]) => ReactNode;
}) {
  const [items, setItems] = useState<T[]>([]);
  const [cursor, setCursor] = useState<string>();
  const [next, setNext] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>();
  const [retry, setRetry] = useState(0);
  const load = useRef(props.load);
  load.current = props.load;

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setLoading(true);
    setError(undefined);
    load.current(cursor, signal).then(page => {
      if (signal.aborted) return;
      setItems(previous => previous.concat(page.items));
      setNext(page.next_cursor);
      setLoading(false);
    }, reason => {
      if (signal.aborted) return;
      setError(reason);
      setLoading(false);
    });
    return () => controller.abort();
  }, [cursor, retry]);

  return (
    <div className="option-list">
      {props.children(items)}
      {loading ? <Spinner /> : error ? (
        <ErrorState error={error} onRetry={() => setRetry(count => count + 1)} />
      ) : next ? (
        <button type="button" className="text-button" onClick={() => setCursor(next)}>加载更多</button>
      ) : items.length === 0 && <EmptyState title="暂无记录" />}
    </div>
  );
}

export function HistorySheet({ onClose, onSelect }: {
  onClose: () => void;
  onSelect: (id: number | null) => void;
}) {
  return (
    <Sheet title="历史会话" onClose={onClose}
      footer={<button className="btn btn--primary btn--block" onClick={() => onSelect(null)}>新建会话</button>}>
      <PagedOptions load={(cursor, signal) => listAgentSessions({ cursor }, signal)}>
        {items => items.map(item => (
          <button className="option option--stacked" key={item.id} onClick={() => onSelect(item.id)}>
            <span className="trace-text">{item.title || "会话 " + item.id}</span>
            <span className="muted">{timeLabel(item.updated_at)}</span>
          </button>
        ))}
      </PagedOptions>
    </Sheet>
  );
}

export function ScopePicker({ scope, onChange }: { scope: AgentScope; onChange: (scope: AgentScope) => void }) {
  const [picker, setPicker] = useState<"recording" | "shelf" | null>(null);
  const recording = picker === "recording";
  const selected = recording ? scope.recording_id : scope.shelf_id;
  const label = recording ? "不限录像" : "不限货架";
  function select(event?: AgentEvent) {
    if (recording) {
      const id = event?.recording_id;
      if (id !== scope.recording_id) onChange(id ? { recording_id: id } : {});
    } else {
      const next: AgentScope = {};
      if (scope.recording_id) next.recording_id = scope.recording_id;
      if (event?.shelf_id) next.shelf_id = event.shelf_id;
      onChange(next);
    }
    setPicker(null);
  }

  return (
    <>
      <button type="button" className="chip" onClick={() => setPicker("recording")}>
        <Film size={13} aria-hidden />{scope.recording_id ? "录像 " + scope.recording_id : "不限录像"}
      </button>
      <button type="button" className="chip" onClick={() => setPicker("shelf")}>
        <MapPin size={13} aria-hidden />{scope.shelf_id ?? "不限货架"}
      </button>
      {picker && createPortal(
        <Sheet title={recording ? "选择录像" : "区域 / 货架"} onClose={() => setPicker(null)}>
          <PagedOptions load={(cursor, signal) => listAgentEvents({
            cursor, recording_id: recording ? undefined : scope.recording_id,
          }, signal)}>
            {items => {
              const choices = new Map<number, AgentEvent>();
              for (const item of items) {
                const id = recording ? item.recording_id : item.shelf_id;
                if (id && !choices.has(id)) choices.set(id, item);
              }
              return (
                <>
                  <button className={"option" + (selected ? "" : " is-selected")} onClick={() => select()}>{label}</button>
                  {Array.from(choices, ([id, event]) => (
                    <button key={id} className={"option option--stacked" + (selected === id ? " is-selected" : "")}
                      onClick={() => select(event)}>
                      {recording ? "录像 " + id : id}
                      {recording && <span className="muted">{event.camera_id ?? "未知机位"} · {timeLabel(event.started_at)}</span>}
                    </button>
                  ))}
                  {items.length > 0 && !choices.size && <p className="muted">已读取的事件暂无货架信息</p>}
                </>
              );
            }}
          </PagedOptions>
        </Sheet>, document.body
      )}
    </>
  );
}

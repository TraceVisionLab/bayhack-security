import { ChevronRight } from "lucide-react";
import type { MonitorEvent } from "../api/monitor";
import { actionLabel, durationLabel, timeLabel } from "../format";
import { cameraDef, roleOfAction } from "../station";
import { Tag } from "./ui";

/** One real backend event as a timeline row; keeps the original camera id. */
export function EventRow(props: { event: MonitorEvent; onOpen: (event: MonitorEvent) => void }) {
  const { event } = props;
  const role = cameraDef(roleOfAction(event.action));
  return (
    <li>
      <button type="button" className="timeline__item" onClick={() => props.onOpen(event)}>
        <span className="timeline__rail" aria-hidden><i /></span>
        <span className="timeline__body">
          <span className="timeline__head">
            <span className="timeline__title">{actionLabel(event.action)}</span>
            <span className="timeline__time mono">{timeLabel(event.started_at)}</span>
          </span>
          <span className="timeline__sub">
            {role.name} · 原编号 {event.camera_id ?? "未编号"}
            {event.human_id ? ` · ${event.human_id}` : " · 未识别人物"}
            {event.action === "interaction" && event.shelf_id != null
              ? ` · 货架 ${event.shelf_id}${event.levels != null ? ` 第 ${event.levels} 层` : ""}`
              : ""}
            {` · ${durationLabel(event.duration_ms)}`}
          </span>
          <span className="tag-row">
            <Tag tone={event.action === "interaction" ? "blue" : "neutral"}>{role.name}机位</Tag>
            <span className="muted mono">#{event.id}</span>
          </span>
        </span>
        <ChevronRight size={17} className="timeline__chevron" aria-hidden />
      </button>
    </li>
  );
}

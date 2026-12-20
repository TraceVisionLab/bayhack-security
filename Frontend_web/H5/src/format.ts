import { ApiError } from "./api/errors";
import type { Decision, DetectionSource, ObservationStatus, OnlineStatus, RunStatus, SourceMode } from "./api/types";

export const EVENT_TYPE_LABEL: Record<string, string> = {
  enter_zone: "进入区域",
  dwell: "区域停留",
  shelf_interaction: "货架交互候选",
  leave_zone: "离开区域",
};

export const eventTypeLabel = (type: string) => EVENT_TYPE_LABEL[type] ?? "检测事件";

export const OBSERVATION_LABEL: Record<ObservationStatus, string> = {
  candidate: "待人工核查",
  observed: "画面观测记录",
};

// Demo sources stay unlabeled so no implementation mode leaks into the UI.
export const DETECTION_LABEL: Partial<Record<DetectionSource, string>> = {
  automatic: "自动检测",
  manual: "人工标注",
};

export const SOURCE_LABEL: Partial<Record<SourceMode, string>> = {
  sdk: "SDK 原片",
  prerecorded: "真实预录",
};

export const DECISION_LABEL: Record<Decision, string> = {
  confirmed: "已确认",
  dismissed: "已排除",
  uncertain: "待确认",
};

export const ONLINE_LABEL: Record<OnlineStatus, string> = {
  online: "在线",
  offline: "离线",
  unknown: "状态未知",
};

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  running: "正在核查",
  completed: "已完成",
  stopped: "已停止",
  failed: "未完成",
};

/** Video-relative offset as m:ss (h:mm:ss beyond an hour). */
export function offsetLabel(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

export function rangeLabel(start: number, end: number): string {
  return start === end ? offsetLabel(start) : `${offsetLabel(start)}–${offsetLabel(end)}`;
}

const timeFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
});
const fullTimeFormat = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
});

export function timeLabel(iso: string | null | undefined): string {
  if (!iso) return "时间未知";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "时间未知" : timeFormat.format(date);
}

export function fullTimeLabel(iso: string | null | undefined): string {
  if (!iso) return "时间未知";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "时间未知" : fullTimeFormat.format(date);
}

/** "09-17 17:19:39" style clock used on offline camera overlays. */
export function clockLabel(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

/** Friendly Chinese text for any failure; raw errors never reach the screen. */
export function errorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) return "操作未完成,请稍后重试。";
  const { status, code } = error;
  if (code === "agent_timeout") return "助手响应超时，请重试。";
  if (code === "agent_stream_interrupted") return "生成中断，请重试。";
  if (code === "session_busy") return "当前会话正在生成回答，请稍后重试。";
  if (code === "dependency_unavailable") return "服务暂时不可用，请稍后重试。";
  if (code === "not_configured") return "尚未连接后端服务,请稍后重试。";
  if (code === "network_unavailable") return "网络连接失败,请检查网络后重试。";
  if (status === 401) return "登录状态已失效,请重新登录。";
  if (status === 403) return "当前账号无权访问此会话、录像或证据,请检查后端授权。";
  if (status === 404 && code === "media_missing") return "关键帧当前缺失,原始引用仍保留。";
  if (status === 404) return "对应的资源暂不可访问,请刷新后重试。";
  if (code === "invalid_question") return "请输入 1 至 2000 字的问题。";
  if (code === "invalid_scope") return "请先选择已发布录像及其有效区域。";
  if (code === "real_recording_required") return "请选择已发布的真实录像。";
  if (code === "invalid_media") return "关键帧文件不可显示,原始引用仍保留。";
  if (code === "response_too_large") return "返回内容超过本次读取限制。";
  if (code === "invalid_response" || code === "invalid_plan") return "服务端返回的数据不符合接口约定,请重试。";
  if (status === 422) return "请求范围或配置不符合后端要求,请检查录像和区域。";
  if (status === 429) return "请求过于频繁,请稍后重试。";
  if (status >= 500) return "服务暂时不可用,请稍后重试。";
  return "操作未完成,请稍后重试。";
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

/** Deterministic small PRNG so procedural previews/frames are stable per seed. */
export function seededRandom(seedText: string): () => number {
  let hash = 2166136261;
  for (let i = 0; i < seedText.length; i++) {
    hash ^= seedText.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  let state = hash >>> 0 || 1;
  return () => {
    state ^= state << 13;
    state >>>= 0;
    state ^= state >> 17;
    state ^= state << 5;
    state >>>= 0;
    return state / 4294967296;
  };
}

export const ACTION_LABEL: Record<string, string> = {
  in: "进入驿站",
  out: "离开驿站",
  interaction: "货架交互",
};

export const actionLabel = (action: string | null | undefined): string =>
  action ? (ACTION_LABEL[action] ?? "检测事件") : "未知动作";

export const VERDICT_LABEL: Record<string, string> = {
  consistent: "一致",
  inconsistent: "不一致",
  inconclusive: "证据不足",
};

export const verdictLabel = (verdict: string | null | undefined): string =>
  verdict ? (VERDICT_LABEL[verdict] ?? verdict) : "未判定";

/** Milliseconds duration as whole seconds for compact event rows. */
export function durationLabel(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return "时长未知";
  const s = Math.round(ms / 1000);
  return s < 60 ? `${s} 秒` : `${Math.floor(s / 60)} 分 ${s % 60} 秒`;
}

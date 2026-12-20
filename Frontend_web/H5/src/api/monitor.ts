import { getServiceConfig, queryString, requestResponse } from "./client";
import { ApiError } from "./errors";

// Real read-only monitoring API (see Frontend_web/FRONTEND_API.md §1.3, §3).
// Media URLs arrive already prefixed with /api/v1; resolve them against the
// API origin instead of re-prefixing the configured base URL.

export type MonitorAction = "in" | "out" | "interaction";

export interface MonitorEvent {
  id: number;
  human_id: string | null;
  action: MonitorAction;
  camera_id: string | null;
  started_at: string | null;
  ended_at: string | null;
  recording_id: number;
  shelf_id: number | null;
  levels: number | null;
  review_reasons?: string[];
  duration_ms: number | null;
}

export interface EventPage {
  items: MonitorEvent[];
  next_cursor: string | null;
}

export interface HomeSummary {
  window: { time_from: string; time_to: string };
  in_count: number;
  out_count: number;
  interaction_count: number;
  total_count: number;
  latest_event_at: string | null;
  recent_events: MonitorEvent[];
  generated_at: string;
}

export interface PersonProfile {
  id: number;
  human_id: string;
  first_seen_at: string | null;
  cover_available: boolean;
  cover_url: string | null;
  latest_event_id: number | null;
  latest_action: MonitorAction | null;
  latest_started_at: string | null;
  event_count: number;
}

export interface PersonDetail extends PersonProfile {
  recent_events: MonitorEvent[];
}

export interface MonitorRecording {
  id: number;
  started_at: string | null;
  ended_at: string | null;
  human_id: string | null;
  action: MonitorAction | null;
  duration_ms: number | null;
  media_available: boolean;
  media_url: string | null;
  annotated_media_available: boolean;
  annotated_media_url: string | null;
  offset_seconds: number | null;
}

export interface MonitorFrame {
  id: number;
  event_id: number;
  frame_index: number;
  shelf_id: number | null;
  levels: number | null;
  captured_at: string | null;
  frame_offset_seconds: number | null;
  image_available: boolean;
  image_url: string | null;
  annotated_image_available: boolean;
  annotated_image_url: string | null;
}

export interface VideoAnalysis {
  status: "pending" | "running" | "completed" | "failed";
  description: string | null;
  interaction_review: {
    verdict: "consistent" | "inconsistent" | "inconclusive" | null;
    checks: Record<string, { verdict: string | null; reason: string | null }>;
    observed: {
      contact?: string | null;
      shelf_id?: number | null;
      levels?: number | null;
      start_ms?: number | null;
      end_ms?: number | null;
    };
    evidence: Array<{ start_ms: number; end_ms: number; note: string; frame_indices: number[] }>;
  } | null;
  error_code: string | null;
  finished_at: string | null;
}

export interface MonitorEventDetail {
  event: MonitorEvent;
  recording: MonitorRecording;
  frames: MonitorFrame[];
  person: { human_id: string; cover_available: boolean; cover_url: string | null } | null;
  video_analysis: VideoAnalysis | null;
}

export interface EventQuery {
  action?: MonitorAction;
  human_id?: string;
  camera_id?: string;
  shelf_id?: number;
  levels?: number;
  recording_id?: number;
  time_from?: string;
  time_to?: string;
  cursor?: string;
  limit?: number;
}

/** Browser-local today [midnight, next midnight) as UTC ISO bounds. */
export function todayWindow(now = new Date()): { time_from: string; time_to: string } {
  const start = new Date(now);
  start.setHours(0, 0, 0, 0);
  const end = new Date(start);
  end.setDate(end.getDate() + 1);
  return { time_from: start.toISOString(), time_to: end.toISOString() };
}

export function requireEventId(id: number | string): number {
  const value = typeof id === "string" ? Number(id) : id;
  if (!Number.isSafeInteger(value) || value < 1) throw new ApiError(0, "invalid_request");
  return value;
}

async function requestJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await requestResponse(path, { signal });
  try {
    return (await response.json()) as T;
  } catch {
    signal?.throwIfAborted();
    throw new ApiError(response.status, "invalid_response", response.headers.get("X-Request-ID") ?? undefined);
  }
}

export function getHomeSummary(signal?: AbortSignal, window = todayWindow()): Promise<HomeSummary> {
  return requestJson("/home/summary" + queryString(window), signal);
}

export function listMonitorEvents(query: EventQuery = {}, signal?: AbortSignal): Promise<EventPage> {
  return requestJson("/events" + queryString({ ...query, limit: query.limit ?? 20 }), signal);
}

export function getMonitorEvent(eventId: number | string, signal?: AbortSignal): Promise<MonitorEventDetail> {
  return requestJson(`/events/${requireEventId(eventId)}`, signal);
}

export function listPersonProfiles(
  params: { cursor?: string; limit?: number } = {},
  signal?: AbortSignal,
): Promise<{ items: PersonProfile[]; next_cursor: string | null }> {
  return requestJson("/person-profiles" + queryString({ limit: params.limit ?? 20, cursor: params.cursor }), signal);
}

export function getPersonProfile(humanId: string, signal?: AbortSignal): Promise<PersonDetail> {
  if (!humanId.trim()) throw new ApiError(0, "invalid_request");
  return requestJson(`/person-profiles/${encodeURIComponent(humanId)}`, signal);
}

/** Resolve a server media path against the API origin; null stays null. */
export function mediaSrc(path: string | null | undefined, origin?: string): string | null {
  if (!path) return null;
  if (/^https?:\/\//i.test(path)) return path;
  const base = origin ?? (typeof window !== "undefined" ? window.location.href : undefined);
  if (!base) return path;
  try {
    return new URL(path, new URL(getServiceConfig().baseUrl, base)).href;
  } catch {
    return path;
  }
}

// --- Cursor feed with door in/out merging -----------------------------------

export type FeedFilter = "all" | "door" | "shelf";
export type CameraRole = "door" | "shelf";

export type FetchEventPage = (
  query: { action?: MonitorAction; cursor?: string; limit: number },
  signal?: AbortSignal,
) => Promise<EventPage>;

interface StreamState {
  action?: MonitorAction;
  cursor: string | null;
  queue: MonitorEvent[];
  exhausted: boolean;
}

const FILTER_ACTIONS: Record<FeedFilter, Array<MonitorAction | undefined>> = {
  all: [undefined],
  door: ["in", "out"],
  shelf: ["interaction"],
};

/**
 * Paged event stream over the single-action cursor API. The door filter keeps
 * one stream per action, refills an empty head stream before comparing, and
 * always emits the larger id first, so merged pages stay id-descending with
 * no duplicates or gaps across page boundaries.
 */
export class EventFeed {
  private readonly streams: StreamState[];
  private readonly emitted = new Set<number>();
  private readonly fetchPage: FetchEventPage;
  private readonly pageSize: number;

  constructor(filter: FeedFilter, fetchPage: FetchEventPage = listMonitorEvents, pageSize = 20) {
    this.fetchPage = fetchPage;
    this.pageSize = pageSize;
    this.streams = FILTER_ACTIONS[filter].map((action) => ({
      action, cursor: null, queue: [], exhausted: false,
    }));
  }

  get hasMore(): boolean {
    return this.streams.some((s) => s.queue.length > 0 || !s.exhausted);
  }

  private async ensureHead(stream: StreamState, signal?: AbortSignal): Promise<void> {
    while (stream.queue.length === 0 && !stream.exhausted) {
      const page = await this.fetchPage({
        action: stream.action,
        cursor: stream.cursor ?? undefined,
        limit: this.pageSize,
      }, signal);
      stream.queue.push(...page.items);
      stream.cursor = page.next_cursor;
      if (page.next_cursor === null) stream.exhausted = true;
      if (page.items.length === 0 && page.next_cursor === null) break;
    }
  }

  async loadMore(signal?: AbortSignal): Promise<MonitorEvent[]> {
    const out: MonitorEvent[] = [];
    while (out.length < this.pageSize) {
      for (const stream of this.streams) await this.ensureHead(stream, signal);
      let best: StreamState | null = null;
      for (const stream of this.streams) {
        const head = stream.queue[0];
        if (head && (!best || head.id > (best.queue[0]?.id ?? -1))) best = stream;
      }
      if (!best) break;
      const event = best.queue.shift() as MonitorEvent;
      if (this.emitted.has(event.id)) continue;
      this.emitted.add(event.id);
      out.push(event);
    }
    return out;
  }
}

// --- Evidence positioning helpers (pure, unit-tested) -----------------------

/** Seconds to seek into the recording for the event itself, if known. */
export function seekSecondsForEvent(detail: Pick<MonitorEventDetail, "recording">): number | null {
  const offset = detail.recording?.offset_seconds;
  return typeof offset === "number" && Number.isFinite(offset) && offset >= 0 ? offset : null;
}

/** Seconds to seek into the recording for a keyframe, if known. */
export function seekSecondsForFrame(frame: Pick<MonitorFrame, "frame_offset_seconds">): number | null {
  const offset = frame.frame_offset_seconds;
  return typeof offset === "number" && Number.isFinite(offset) && offset >= 0 ? offset : null;
}

export function isAnalysisTerminal(analysis: VideoAnalysis | null | undefined): boolean {
  return analysis?.status === "completed" || analysis?.status === "failed";
}

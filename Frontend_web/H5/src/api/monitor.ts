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

// --- Public demo data (GitHub Pages build, VITE_DEMO_MODE=mock) -------------
// No backend exists on the static demo host, so the monitoring pages serve
// clearly-labelled sample events instead of failing. Real deployments leave
// VITE_DEMO_MODE unset and always read the backend above.

const DEMO_MODE = import.meta.env.VITE_DEMO_MODE === "mock";

function demoEvents(now = new Date()): MonitorEvent[] {
  const at = (minutesAgo: number) => new Date(now.getTime() - minutesAgo * 60_000).toISOString();
  const rows: Array<[number, string, MonitorAction, string, number, number | null, number | null]> = [
    // id, human_id, action, camera_id, minutesAgo, shelf_id, levels
    [108, "P-001", "out", "door", 6, null, null],
    [107, "P-001", "interaction", "shelf", 9, 3, 2],
    [106, "P-001", "in", "door", 14, null, null],
    [105, "P-002", "interaction", "shelf", 32, 1, 3],
    [104, "P-002", "in", "door", 38, null, null],
    [103, "P-003", "out", "door", 57, null, null],
    [102, "P-003", "interaction", "shelf", 64, 2, 1],
    [101, "P-003", "in", "door", 71, null, null],
  ];
  return rows.map(([id, human_id, action, camera_id, minutesAgo, shelf_id, levels]) => ({
    id, human_id, action, camera_id,
    started_at: at(minutesAgo), ended_at: at(minutesAgo - 1),
    recording_id: 900 + id, shelf_id, levels,
    review_reasons: action === "interaction" ? ["演示数据"] : [],
    duration_ms: 42_000,
  }));
}

function demoProfiles(events: MonitorEvent[]): PersonProfile[] {
  const byHuman = new Map<string, MonitorEvent[]>();
  for (const event of events) {
    if (!event.human_id) continue;
    byHuman.set(event.human_id, [...(byHuman.get(event.human_id) ?? []), event]);
  }
  return [...byHuman.entries()].map(([human_id, own], index) => ({
    id: index + 1, human_id,
    first_seen_at: own[own.length - 1].started_at,
    cover_available: false, cover_url: null,
    latest_event_id: own[0].id, latest_action: own[0].action,
    latest_started_at: own[0].started_at, event_count: own.length,
  }));
}

export function getHomeSummary(signal?: AbortSignal, window = todayWindow()): Promise<HomeSummary> {
  if (DEMO_MODE) {
    const events = demoEvents();
    const count = (action: MonitorAction) => events.filter((e) => e.action === action).length;
    return Promise.resolve({
      window,
      in_count: count("in"), out_count: count("out"),
      interaction_count: count("interaction"), total_count: events.length,
      latest_event_at: events[0]?.started_at ?? null,
      recent_events: events.slice(0, 5),
      generated_at: new Date().toISOString(),
    });
  }
  return requestJson("/home/summary" + queryString(window), signal);
}

export function listMonitorEvents(query: EventQuery = {}, signal?: AbortSignal): Promise<EventPage> {
  if (DEMO_MODE) {
    let items = demoEvents();
    if (query.action) items = items.filter((e) => e.action === query.action);
    if (query.human_id) items = items.filter((e) => e.human_id === query.human_id);
    if (query.camera_id) items = items.filter((e) => e.camera_id === query.camera_id);
    if (query.shelf_id != null) items = items.filter((e) => e.shelf_id === query.shelf_id);
    if (query.levels != null) items = items.filter((e) => e.levels === query.levels);
    if (query.cursor) items = items.filter((e) => e.id < Number(query.cursor));
    const limit = query.limit ?? 20;
    const page = items.slice(0, limit);
    return Promise.resolve({
      items: page,
      next_cursor: items.length > limit ? String(page[page.length - 1].id) : null,
    });
  }
  return requestJson("/events" + queryString({ ...query, limit: query.limit ?? 20 }), signal);
}

export function getMonitorEvent(eventId: number | string, signal?: AbortSignal): Promise<MonitorEventDetail> {
  if (DEMO_MODE) {
    const id = requireEventId(eventId);
    const event = demoEvents().find((e) => e.id === id) ?? demoEvents()[0];
    return Promise.resolve({
      event,
      recording: {
        id: event.recording_id, started_at: event.started_at, ended_at: event.ended_at,
        human_id: event.human_id, action: event.action,
        duration_ms: event.duration_ms, media_available: false, media_url: null,
        annotated_media_available: false, annotated_media_url: null, offset_seconds: 0,
      },
      frames: [],
      person: event.human_id
        ? { human_id: event.human_id, cover_available: false, cover_url: null }
        : null,
      video_analysis: null,
    });
  }
  return requestJson(`/events/${requireEventId(eventId)}`, signal);
}

export function listPersonProfiles(
  params: { cursor?: string; limit?: number } = {},
  signal?: AbortSignal,
): Promise<{ items: PersonProfile[]; next_cursor: string | null }> {
  if (DEMO_MODE) {
    return Promise.resolve({ items: demoProfiles(demoEvents()), next_cursor: null });
  }
  return requestJson("/person-profiles" + queryString({ limit: params.limit ?? 20, cursor: params.cursor }), signal);
}

export function getPersonProfile(humanId: string, signal?: AbortSignal): Promise<PersonDetail> {
  if (!humanId.trim()) throw new ApiError(0, "invalid_request");
  if (DEMO_MODE) {
    const events = demoEvents().filter((e) => e.human_id === humanId);
    const profile = demoProfiles(demoEvents()).find((p) => p.human_id === humanId);
    if (!profile) throw new ApiError(404, "not_found");
    return Promise.resolve({ ...profile, recent_events: events });
  }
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

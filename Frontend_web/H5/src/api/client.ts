import { ApiError } from "./errors";
import type {
  AlarmMessage, Camera, Conversation, DeviceGroup, EventBundle, EventList, Evidence,
  Message, Page, Plan, Query, Recording, Review, Run, User,
} from "./types";

// ---------------------------------------------------------------------------
// Service configuration & mode switch.
//
// Default: "mock" — every call below is served by ./mock.ts, no network.
// Set mode to "real" (Profile → 服务设置) once the backend is ready; calls
// then go to same-origin /api/v1 with the stored Bearer token. The REST
// paths mirror the reference backend contract (docs/api/openapi.json).
// ---------------------------------------------------------------------------

export type ServiceMode = "mock" | "real";

export interface ServiceConfig {
  mode: ServiceMode;
  baseUrl: string;
  bearer: string;
}

const STORAGE_KEY = "bayhack.service";
const DEFAULT_CONFIG: ServiceConfig = { mode: "mock", baseUrl: "/api/v1", bearer: "" };

let current: ServiceConfig = readStore();
const listeners = new Set<() => void>();

function readStore(): ServiceConfig {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULT_CONFIG };
    const value = JSON.parse(raw) as Partial<ServiceConfig>;
    return {
      mode: value.mode === "real" ? "real" : "mock",
      baseUrl: typeof value.baseUrl === "string" && value.baseUrl ? value.baseUrl : "/api/v1",
      bearer: typeof value.bearer === "string" ? value.bearer : "",
    };
  } catch {
    return { ...DEFAULT_CONFIG };
  }
}

export function getServiceConfig(): ServiceConfig {
  return current;
}

export function subscribeServiceConfig(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function saveServiceConfig(next: ServiceConfig) {
  current = { ...next, baseUrl: next.baseUrl.trim().replace(/\/$/, "") || "/api/v1" };
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(current));
  } catch { /* storage unavailable: config stays in memory */ }
  listeners.forEach((listener) => listener());
}

export const isMockMode = () => current.mode === "mock";

// --- real-mode HTTP ---------------------------------------------------------

const ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$/;
export function requireId(value: string): string {
  if (!ID_PATTERN.test(value)) throw new ApiError(0, "invalid_request");
  return value;
}

export function queryString(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

interface RequestOptions {
  method?: "GET" | "POST";
  body?: unknown;
  signal?: AbortSignal;
  accept?: string;
}

export async function requestResponse(path: string, options: RequestOptions = {}): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${current.baseUrl}${path}`, {
      method: options.method ?? (options.body === undefined ? "GET" : "POST"),
      headers: {
        Accept: options.accept ?? "application/json",
        ...(current.bearer ? { Authorization: `Bearer ${current.bearer}` } : {}),
        ...(options.body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      credentials: "omit",
      cache: "no-store",
    });
  } catch (error) {
    options.signal?.throwIfAborted();
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_unavailable");
  }
  if (!response.ok) {
    let code = "http_error";
    let requestId = response.headers.get("X-Request-ID") ?? undefined;
    let message: string | undefined;
    try {
      type ErrorBody = { code?: unknown; message?: unknown; request_id?: unknown };
      const body = (await response.json()) as (ErrorBody & { error?: ErrorBody }) | null;
      const detail = body?.error ?? body;
      if (typeof detail?.code === "string") code = detail.code;
      if (typeof detail?.message === "string") message = detail.message;
      if (typeof detail?.request_id === "string") requestId = detail.request_id;
    } catch { /* non-JSON error body keeps the generic code */ }
    options.signal?.throwIfAborted();
    throw new ApiError(response.status, code, requestId, message);
  }
  return response;
}

async function realRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await requestResponse(path, options);
  return (await response.json()) as T;
}

export function newId(prefix: "conv" | "msg" | "run" | "rev"): string {
  const hex = crypto.randomUUID().replace(/-/g, "");
  return `${prefix}_${hex}`;
}

const delay = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

// --- public service API (mock or real) -------------------------------------

export async function getUser(signal?: AbortSignal): Promise<User> {
  if (isMockMode()) { await delay(180); return (await import("./mock")).mockUser; }
  return (await realRequest<{ user: User }>("/user", { signal })).user;
}

export async function listGroups(signal?: AbortSignal): Promise<DeviceGroup[]> {
  if (isMockMode()) { await delay(120); return (await import("./mock")).mockGroups; }
  return (await realRequest<{ groups: DeviceGroup[] }>("/device-groups", { signal })).groups;
}

export async function listCameras(signal?: AbortSignal): Promise<Camera[]> {
  if (isMockMode()) { await delay(220); return (await import("./mock")).mockCameras; }
  return (await realRequest<{ cameras: Camera[] }>("/cameras", { signal })).cameras;
}

export async function getCamera(cameraId: string, signal?: AbortSignal): Promise<Camera> {
  if (isMockMode()) {
    await delay(140);
    const found = (await import("./mock")).mockCameras.find((c) => c.camera_id === cameraId);
    if (!found) throw new ApiError(404, "not_found");
    return found;
  }
  return (await realRequest<{ camera: Camera }>(`/cameras/${requireId(cameraId)}`, { signal })).camera;
}

export async function listRecordings(signal?: AbortSignal, cameraId?: string): Promise<Recording[]> {
  if (isMockMode()) {
    await delay(200);
    const all = (await import("./mock")).mockRecordings;
    return cameraId ? all.filter((r) => r.camera_id === cameraId) : all;
  }
  const path = "/recordings" + queryString({ camera_id: cameraId ? requireId(cameraId) : undefined });
  return (await realRequest<{ recordings: Recording[] }>(path, { signal })).recordings;
}

export async function getRecording(id: string, signal?: AbortSignal): Promise<Recording> {
  if (isMockMode()) {
    await delay(120);
    const found = (await import("./mock")).mockRecordings.find((r) => r.recording_id === id);
    if (!found) throw new ApiError(404, "not_found");
    return found;
  }
  return (await realRequest<{ recording: Recording }>(`/recordings/${requireId(id)}`, { signal })).recording;
}

export async function listEvents(scope: Query, signal?: AbortSignal): Promise<EventList> {
  if (isMockMode()) {
    await delay(240);
    return (await import("./mock")).mockListEvents(scope);
  }
  const path = "/events" + queryString({
    recording_id: requireId(scope.recording_id),
    camera_id: requireId(scope.camera_id),
    zone_id: requireId(scope.zone_id),
    start_offset_ms: scope.start_offset_ms,
    end_offset_ms: scope.end_offset_ms,
  });
  return realRequest<EventList>(path, { signal });
}

export async function getEvent(id: string, signal?: AbortSignal): Promise<EventBundle> {
  if (isMockMode()) {
    await delay(160);
    return (await import("./mock")).mockGetEvent(id);
  }
  return realRequest<EventBundle>(`/events/${requireId(id)}`, { signal });
}

export async function listAlarms(signal?: AbortSignal): Promise<AlarmMessage[]> {
  if (isMockMode()) { await delay(160); return (await import("./mock")).mockAlarms; }
  return (await realRequest<{ messages: AlarmMessage[] }>("/alarm-messages", { signal })).messages;
}

export async function listReviews(signal?: AbortSignal): Promise<Review[]> {
  if (isMockMode()) { await delay(180); return (await import("./mock")).readMockReviews(); }
  return (await realRequest<{ reviews: Review[] }>("/review-records", { signal })).reviews;
}

export async function createReview(input: {
  eventId: string; decision: Review["decision"]; note: string | null; query: Query;
}, signal?: AbortSignal): Promise<Review> {
  if (isMockMode()) {
    await delay(220);
    return (await import("./mock")).mockCreateReview(input);
  }
  return (await realRequest<{ review: Review }>("/review-records", {
    body: { review_id: newId("rev"), event_id: requireId(input.eventId), decision: input.decision, note: input.note, query: input.query },
    signal,
  })).review;
}

// --- AI trace (assistant) ----------------------------------------------------

export async function createConversation(conversationId: string, signal?: AbortSignal): Promise<Conversation> {
  if (isMockMode()) { await delay(120); return { conversation_id: conversationId, created_at: new Date().toISOString() }; }
  return (await realRequest<{ conversation: Conversation }>("/agent/conversations", {
    body: { conversation_id: requireId(conversationId) }, signal,
  })).conversation;
}

export async function listConversations(signal?: AbortSignal): Promise<Page<Conversation>> {
  if (isMockMode()) { await delay(140); return (await import("./mock")).mockListConversations(); }
  const value = await realRequest<{ conversations: Conversation[]; next_cursor: string | null }>(
    "/agent/conversations" + queryString({ limit: 20 }), { signal });
  return { items: value.conversations, next_cursor: value.next_cursor };
}

export async function listMessages(conversationId: string, signal?: AbortSignal): Promise<Page<Message>> {
  if (isMockMode()) { await delay(140); return (await import("./mock")).mockListMessages(conversationId); }
  const value = await realRequest<{ messages: Message[]; next_cursor: string | null }>(
    `/agent/conversations/${requireId(conversationId)}/messages` + queryString({ limit: 50 }), { signal });
  return { items: value.messages, next_cursor: value.next_cursor };
}

export async function createMessage(conversationId: string, messageId: string, content: string, signal?: AbortSignal): Promise<Message> {
  if (isMockMode()) {
    await delay(160);
    return (await import("./mock")).mockCreateMessage(conversationId, messageId, content);
  }
  return (await realRequest<{ message: Message }>(`/agent/conversations/${requireId(conversationId)}/messages`, {
    body: { message_id: requireId(messageId), content }, signal,
  })).message;
}

export async function createPlan(inputMessageId: string, scope: Query, signal?: AbortSignal): Promise<Plan> {
  if (isMockMode()) {
    await delay(650);
    return (await import("./mock")).mockCreatePlan(scope);
  }
  return realRequest<Plan>("/agent/plans", { body: { input_message_id: requireId(inputMessageId), scope }, signal });
}

export async function startRun(runId: string, inputMessageId: string, plan: Plan, signal?: AbortSignal): Promise<Run> {
  if (isMockMode()) {
    await delay(500);
    return (await import("./mock")).mockStartRun(runId, inputMessageId, plan);
  }
  return realRequest<Run>("/agent/runs", {
    body: { run_id: requireId(runId), input_message_id: requireId(inputMessageId), plan }, signal,
  });
}

export async function getRun(runId: string, signal?: AbortSignal): Promise<Run> {
  if (isMockMode()) { await delay(120); return (await import("./mock")).mockGetRun(runId); }
  return realRequest<Run>(`/agent/runs/${requireId(runId)}`, { signal });
}

export async function stopRun(runId: string, signal?: AbortSignal): Promise<Run> {
  if (isMockMode()) { await delay(150); return (await import("./mock")).mockStopRun(runId); }
  return realRequest<Run>(`/agent/runs/${requireId(runId)}/stop`, { body: {}, signal });
}

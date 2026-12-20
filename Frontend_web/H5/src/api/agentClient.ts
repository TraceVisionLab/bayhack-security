import type { AgentEvent, AgentEventDetail, AgentMessage, AgentSession } from "./agentTypes";
import { getServiceConfig, queryString, requestResponse } from "./client";
import { ApiError } from "./errors";
import type { Page } from "./types";

export function requireAgentId(id: number): number {
  if (!Number.isSafeInteger(id) || id < 1) throw new ApiError(0, "invalid_request");
  return id;
}

export async function requestJson<T>(path: string, signal?: AbortSignal, body?: unknown): Promise<T> {
  const response = await requestResponse(path, { body, signal });
  try {
    return (await response.json()) as T;
  } catch {
    signal?.throwIfAborted();
    throw new ApiError(response.status, "invalid_response", response.headers.get("X-Request-ID") ?? undefined);
  }
}

interface PageParams {
  limit?: number;
  cursor?: string;
}

export async function createAgentSession(signal?: AbortSignal): Promise<AgentSession> {
  const session = await requestJson<AgentSession>("/agent/sessions", signal, {});
  if (!Number.isSafeInteger(session?.id) || session.id < 1) throw new ApiError(0, "invalid_response");
  return session;
}

export function listAgentSessions({ limit = 20, cursor }: PageParams = {}, signal?: AbortSignal): Promise<Page<AgentSession>> {
  return requestJson("/agent/sessions" + queryString({ limit, cursor }), signal);
}

export function listAgentMessages(sessionId: number,
  { limit = 100, after_id }: { limit?: number; after_id?: string } = {}, signal?: AbortSignal,
): Promise<Page<AgentMessage>> {
  return requestJson(`/agent/sessions/${requireAgentId(sessionId)}/messages` + queryString({ limit, after_id }), signal);
}

export async function readAgentHistory(sessionId: number, signal: AbortSignal): Promise<AgentMessage[]> {
  const messages: AgentMessage[] = [];
  let after = "0";
  for (;;) {
    const page = await listAgentMessages(sessionId, { after_id: after }, signal);
    messages.push(...page.items);
    if (page.next_cursor === null) return messages;
    if (!(Number(page.next_cursor) > Number(after))) throw new ApiError(0, "invalid_response");
    after = page.next_cursor;
  }
}

export function listAgentEvents({ limit = 100, cursor, recording_id }: PageParams & { recording_id?: number } = {},
  signal?: AbortSignal,
): Promise<Page<AgentEvent>> {
  return requestJson("/events" + queryString({
    limit, cursor, recording_id: recording_id === undefined ? undefined : requireAgentId(recording_id),
  }), signal);
}

export function getAgentEvent(eventId: number, signal?: AbortSignal): Promise<AgentEventDetail> {
  return requestJson(`/events/${requireAgentId(eventId)}`, signal);
}

export function agentMediaUrl(path: string | null, available: boolean): string | null {
  if (!available || !path?.startsWith("/api/v1/")) return null;
  try {
    // Media paths already include /api/v1. Resolve them against the API origin.
    return new URL(path, new URL(getServiceConfig().baseUrl, window.location.href)).href;
  } catch {
    return null;
  }
}

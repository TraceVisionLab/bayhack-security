import { requestJson } from "./agentClient";
import { queryString } from "./client";
import type { AgentAction, AgentEvent, AgentScope } from "./agentTypes";
import type { Page } from "./types";

export interface Summary {
  window: { time_from: string; time_to: string };
  in_count: number;
  out_count: number;
  interaction_count: number;
  total_count: number;
  recent_events: AgentEvent[];
  latest_event_at: string | null;
  generated_at: string;
}

export interface Profile {
  id: number;
  human_id: string;
  first_seen_at: string | null;
  cover_available: boolean;
  cover_url: string | null;
  latest_event_id: number | null;
  latest_action: AgentAction | null;
  latest_started_at: string | null;
  event_count: number;
}

export function todayWindow(now = new Date()) {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const end = new Date(start);
  end.setDate(end.getDate() + 1);
  return { time_from: start.toISOString(), time_to: end.toISOString() };
}

export function getSummary(signal: AbortSignal) {
  return requestJson<Summary>("/home/summary" + queryString(todayWindow()), signal);
}

export function readEvents(params: AgentScope & { limit?: number; cursor?: string }, signal: AbortSignal) {
  return requestJson<Page<AgentEvent>>("/events" + queryString({ ...params }), signal);
}

export function profiles(signal: AbortSignal, cursor?: string) {
  return requestJson<Page<Profile>>("/person-profiles" + queryString({ cursor, limit: 20 }), signal);
}

export function getProfile(id: string, signal: AbortSignal) {
  return requestJson<Profile & { recent_events: AgentEvent[] }>("/person-profiles/" + encodeURIComponent(id), signal);
}

export const cameras = {
  door: { name: "门口", preview: "in.mp4" },
  shelf: { name: "货架", preview: "interaction.mp4" },
} as const;
export type Role = keyof typeof cameras;

export function roleOf(event: AgentEvent): Role {
  return event.action === "interaction" ? "shelf" : "door";
}

interface Stream {
  action?: AgentAction;
  window?: Summary["window"];
  cursor?: string | null;
  buffer: AgentEvent[];
}

export type EventFilter = Role | "all" | "in" | "out";

export function eventStreams(filter: EventFilter, window?: Summary["window"]): Stream[] {
  const actions: (AgentAction | undefined)[] = filter === "door" ? ["in", "out"]
    : [filter === "all" ? undefined : filter === "shelf" ? "interaction" : filter];
  return actions.map(action => ({ action, window, buffer: [] }));
}

// Work on copies so a failed or cancelled merge leaves both cursors retryable.
export async function eventPage(streams: Stream[], signal: AbortSignal, limit = 20) {
  const next = streams.map(s => ({ ...s, buffer: [...s.buffer] }));
  const items: AgentEvent[] = [];
  async function refill(stream: Stream) {
    if (stream.buffer.length || stream.cursor === null) return;
    const page = await readEvents({ ...stream.window, action: stream.action, cursor: stream.cursor, limit }, signal);
    stream.buffer = page.items;
    stream.cursor = page.next_cursor;
  }
  while (items.length < limit) {
    await Promise.all(next.map(refill));
    const newest = next.reduce((a, b) => (a.buffer[0]?.id ?? 0) >= (b.buffer[0]?.id ?? 0) ? a : b);
    const event = newest.buffer.shift();
    if (!event) break;
    items.push(event);
  }
  return { items, next: next.some(s => s.buffer.length || s.cursor !== null) ? next : null };
}

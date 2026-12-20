import { requireAgentId } from "./agentClient";
import type { AgentCitation, AgentScope, AgentStreamDone, AgentStreamEvent, AgentTrace, AgentTraceEvent, AgentTracePerson } from "./agentTypes";
import { requestResponse } from "./client";
import { ApiError } from "./errors";

const IDLE_TIMEOUT_MS = 30_000;
// The backend generates the full answer before the first SSE event, which
// routinely takes 20-45s; only the wait for that first event gets the long budget.
const INITIAL_IDLE_TIMEOUT_MS = 120_000;

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

const isNullableText = (value: unknown) => value === null || typeof value === "string";

function isCitation(value: unknown): value is AgentCitation {
  return isObject(value)
    && isId(value.event_id) && isId(value.recording_id)
    && (value.action_detail_id === null || isId(value.action_detail_id))
    && (value.action === "in" || value.action === "out" || value.action === "interaction")
    && isNullableText(value.human_id)
    && (value.shelf_id === null || (isId(value.shelf_id) && value.shelf_id <= 2147483647))
    && isNullableText(value.started_at) && isNullableText(value.captured_at)
    && (value.levels === null || value.levels === -1 || (isId(value.levels) && value.levels <= 20))
    && (value.frame_index === null || isId(value.frame_index));
}

const isAction = (value: unknown) => value === "in" || value === "out" || value === "interaction";
const isNullableUrl = (value: unknown) => value === null || (typeof value === "string" && value.startsWith("/api/v1/"));
const isNullableOffset = (value: unknown) => value === null || (typeof value === "number" && Number.isFinite(value) && value >= 0);

function isTraceEvent(value: unknown): value is AgentTraceEvent {
  return isObject(value)
    && isId(value.event_id) && isAction(value.action) && isNullableText(value.started_at)
    && isId(value.recording_id) && isNullableText(value.camera_id)
    && (value.shelf_id === null || (isId(value.shelf_id) && value.shelf_id <= 2147483647))
    && (value.levels === null || value.levels === -1 || (isId(value.levels) && value.levels <= 20))
    && isNullableUrl(value.media_url) && isNullableOffset(value.offset_seconds) && isNullableUrl(value.thumbnail_url);
}

function isTracePerson(value: unknown): value is AgentTracePerson {
  return isObject(value)
    && (value.human_id === null || (typeof value.human_id === "string" && value.human_id.length > 0))
    && typeof value.event_count === "number" && Number.isSafeInteger(value.event_count) && value.event_count > 0
    && isNullableText(value.first_interacted_at) && isNullableText(value.last_interacted_at)
    && isNullableUrl(value.icon_url)
    && (value.icon_source === "frame" || value.icon_source === "cover" || value.icon_source === "none")
    && Array.isArray(value.timeline) && value.timeline.length > 0 && value.timeline.every(isTraceEvent)
    && value.timeline.length === value.event_count;
}

function isTrace(value: unknown): value is AgentTrace {
  return isObject(value)
    && value.type === "parcel_lost_trace"
    && typeof value.parcel_no === "string" && value.parcel_no.length > 0
    && ["candidates_found", "only_unknown_events", "no_candidates_in_coverage", "location_incomplete"].includes(value.conclusion as string)
    && isObject(value.anchor)
    && (value.anchor.shelf_id === null || (isId(value.anchor.shelf_id) && value.anchor.shelf_id <= 2147483647))
    && (value.anchor.levels === null || (isId(value.anchor.levels) && value.anchor.levels <= 20))
    && isNullableText(value.anchor.pickup_code) && isNullableText(value.anchor.inbound_at)
    && isObject(value.window)
    && isNullableText(value.window.window_start) && isNullableText(value.window.window_end)
    && typeof value.window.window_source === "string" && isNullableText(value.window.anchor_outbound_at)
    && Array.isArray(value.persons) && value.persons.every(isTracePerson)
    && (value.unknown === null || isTracePerson(value.unknown))
    && typeof value.note === "string";
}

function parseEvent(name: string, json: string): AgentStreamEvent | null {
  let payload: unknown;
  try { payload = JSON.parse(json); } catch { return null; }
  if (!isObject(payload)) return null;

  switch (name) {
    case "": // SSE default event ("message") carries plain text deltas
    case "message":
    case "delta":
      return typeof payload.text === "string" ? { type: "delta", text: payload.text } : null;
    case "citation":
      return isCitation(payload.citation) ? { type: "citation", citation: payload.citation } : null;
    case "trace":
      return isTrace(payload.trace) ? { type: "trace", trace: payload.trace } : null;
    case "done": {
      // Some backend builds omit attachment_count; the stream loop backfills
      // it from the trace events actually received.
      const attachmentCount = payload.attachment_count === undefined ? 0 : payload.attachment_count;
      if (typeof payload.finish_reason !== "string" || !payload.finish_reason
        || typeof payload.citation_count !== "number" || !Number.isSafeInteger(payload.citation_count) || payload.citation_count < 0
        || typeof attachmentCount !== "number" || !Number.isSafeInteger(attachmentCount) || attachmentCount < 0
        || !isId(payload.session_id) || !isId(payload.message_id)) return null;
      return {
        type: "done", finish_reason: payload.finish_reason, citation_count: payload.citation_count,
        attachment_count: attachmentCount, session_id: payload.session_id, message_id: payload.message_id,
      };
    }
    case "error":
      if (typeof payload.code !== "string" || typeof payload.message !== "string" || typeof payload.request_id !== "string") return null;
      return { type: "error", code: payload.code, message: payload.message, request_id: payload.request_id };
    default:
      return null;
  }
}

/** POST one newly submitted question; the server owns the conversation history. */
export async function streamAgentChat(input: { sessionId: number; message: string; scope?: AgentScope },
  onEvent: (event: AgentStreamEvent) => void, signal?: AbortSignal,
): Promise<AgentStreamDone> {
  const sessionId = requireAgentId(input.sessionId);
  const controller = new AbortController();
  const abort = () => controller.abort(signal?.reason);
  if (signal?.aborted) abort();
  else signal?.addEventListener("abort", abort, { once: true });

  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  let responseBody: ReadableStream<Uint8Array> | null = null;
  let requestId: string | undefined;
  let idleTimer: ReturnType<typeof setTimeout> | undefined;
  let hasText = false;
  let receivedEvent = false;
  let traceCount = 0;
  const resetIdleTimer = () => {
    clearTimeout(idleTimer);
    const timeoutMs = receivedEvent ? IDLE_TIMEOUT_MS : INITIAL_IDLE_TIMEOUT_MS;
    idleTimer = setTimeout(() => controller.abort(new ApiError(0,
      hasText ? "agent_stream_interrupted" : "agent_timeout", requestId)), timeoutMs);
  };
  const cancelReader = () => { void reader?.cancel().catch(() => {}); };
  controller.signal.addEventListener("abort", cancelReader, { once: true });
  resetIdleTimer();

  try {
    controller.signal.throwIfAborted();
    const response = await requestResponse(`/agent/sessions/${sessionId}/chat`, {
      body: { message: input.message, ...(input.scope ? { scope: input.scope } : {}) },
      accept: "text/event-stream", signal: controller.signal,
    });
    responseBody = response.body;
    requestId = response.headers.get("X-Request-ID") ?? undefined;
    const invalidResponse = () => new ApiError(response.status, "invalid_response", requestId);
    controller.signal.throwIfAborted();
    if (!responseBody || response.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "text/event-stream") {
      throw invalidResponse();
    }

    reader = responseBody.getReader();
    const decoder = new TextDecoder("utf-8", { fatal: true });
    let buffer = "";
    let eventName = "";
    let dataLines: string[] = [];

    for (;;) {
      const { value, done } = await reader.read();
      controller.signal.throwIfAborted();
      try {
        buffer += decoder.decode(value, { stream: !done });
      } catch { throw invalidResponse(); }

      for (;;) {
        const lineEnd = buffer.search(/[\r\n]/);
        if (lineEnd < 0) break;
        const isCR = buffer[lineEnd] === "\r";
        // A CRLF pair can be split across two network chunks.
        if (isCR && lineEnd === buffer.length - 1 && !done) break;
        const line = buffer.slice(0, lineEnd);
        const separatorLength = isCR && buffer[lineEnd + 1] === "\n" ? 2 : 1;
        buffer = buffer.slice(lineEnd + separatorLength);

        if (line === "") {
          if (dataLines.length === 0) {
            eventName = "";
            continue;
          }
          const event = parseEvent(eventName, dataLines.join("\n"));
          eventName = "";
          dataLines = [];
          if (!event) throw invalidResponse();
          if (event.type === "done" && event.session_id !== sessionId) throw invalidResponse();
          if (event.type === "delta" && event.text.length > 0) {
            hasText = true;
            receivedEvent = true;
            resetIdleTimer();
          } else if (!hasText) {
            receivedEvent = true;
            resetIdleTimer();
          }

          if (event.type === "trace") traceCount += 1;
          let delivered: AgentStreamEvent = event;
          if (event.type === "done") {
            delivered = { ...event, attachment_count: Math.max(event.attachment_count, traceCount) };
          }
          onEvent(delivered);
          controller.signal.throwIfAborted();
          if (delivered.type === "done") return delivered;
          if (event.type === "error") {
            throw new ApiError(response.status, event.code, event.request_id, event.message);
          }
          continue;
        }

        if (line.startsWith(":")) continue; // SSE comment / heartbeat
        const colon = line.indexOf(":");
        const field = colon === -1 ? line : line.slice(0, colon);
        let fieldValue = colon === -1 ? "" : line.slice(colon + 1);
        if (fieldValue.startsWith(" ")) fieldValue = fieldValue.slice(1);
        if (field === "event") eventName = fieldValue;
        else if (field === "data") dataLines.push(fieldValue);
      }

      if (done) throw new ApiError(response.status, "agent_stream_interrupted", requestId);
    }
  } catch (error) {
    controller.signal.throwIfAborted();
    if (error instanceof ApiError) throw error;
    throw new ApiError(0, "agent_stream_interrupted", requestId);
  } finally {
    clearTimeout(idleTimer);
    signal?.removeEventListener("abort", abort);
    controller.signal.removeEventListener("abort", cancelReader);
    if (reader) {
      cancelReader();
      reader.releaseLock();
    } else if (responseBody) {
      void responseBody.cancel().catch(() => {});
    }
  }
}

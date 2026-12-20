const assert = require("node:assert/strict");
const { after, afterEach, test } = require("node:test");
const { mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { buildSync } = require("esbuild");

const testDirectory = mkdtempSync(join(tmpdir(), "bayhack-agent-test-"));
const bundle = join(testDirectory, "agent.cjs");
buildSync({
  stdin: {
    contents: 'export { streamAgentChat } from "../src/api/agentStream"; export { ApiError } from "../src/api/errors";',
    resolveDir: __dirname,
  },
  bundle: true, platform: "node", format: "cjs", outfile: bundle,
});
const { streamAgentChat, ApiError } = require(bundle);
const originalFetch = global.fetch;
const encoder = new TextEncoder();
const input = { sessionId: 12, message: "查询事件", scope: { recording_id: 7, shelf_id: 3 } };
const citation = {
  event_id: 9, recording_id: 7, action_detail_id: 31, human_id: "person-1", action: "interaction",
  started_at: "2026-12-18T09:10:00.000Z", shelf_id: 3, levels: 3, frame_index: 1, captured_at: null,
};
const done = { finish_reason: "stop", citation_count: 1, attachment_count: 0, session_id: 12, message_id: 32 };

afterEach(() => { global.fetch = originalFetch; });
after(() => { rmSync(testDirectory, { recursive: true, force: true }); });

function sse(event, data, newline = "\n") {
  return `event: ${event}${newline}data: ${JSON.stringify(data)}${newline}${newline}`;
}

function streamResponse(text, { close = true, byteByByte = false, onCancel } = {}) {
  return new Response(new ReadableStream({
    start(controller) {
      const bytes = encoder.encode(text);
      if (byteByByte) {
        for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      } else if (bytes.length > 0) {
        controller.enqueue(bytes);
      }
      if (close) controller.close();
    },
    cancel() { onCancel?.(); },
  }), { headers: { "Content-Type": "text/event-stream; charset=utf-8", "X-Request-ID": "test-request" } });
}

test("POSTs the actual scope and parses split UTF-8, CRLF, multiline data and citations in order", async () => {
  const content = ': keepalive\r\n\r\nevent: delta\r\ndata: {"text":\r\ndata: "你好"}\r\n\r\n'
    + sse("citation", { citation }, "\r\n") + sse("delta", { text: "，世界" }) + sse("done", done, "\r\n");
  global.fetch = async (url, request) => {
    assert.equal(url, "/api/v1/agent/sessions/12/chat");
    assert.equal(request.method, "POST");
    assert.equal(request.headers.Accept, "text/event-stream");
    assert.deepEqual(JSON.parse(request.body), { message: input.message, scope: input.scope });
    return streamResponse(content, { byteByByte: true });
  };
  const events = [];
  const result = await streamAgentChat(input, event => events.push(event));
  assert.deepEqual(events, [
    { type: "delta", text: "你好" }, { type: "citation", citation }, { type: "delta", text: "，世界" },
    { type: "done", ...done },
  ]);
  assert.deepEqual(result, { type: "done", ...done });
});

test("exposes a backend error and stops delivering the stream after it", async () => {
  const error = { code: "dependency_unavailable", message: "agent runtime failed", request_id: "error-id" };
  global.fetch = async () => streamResponse(sse("delta", { text: "部分" }) + sse("error", error) + sse("done", done));
  const events = [];
  await assert.rejects(streamAgentChat(input, event => events.push(event)), err => err instanceof ApiError
    && err.code === error.code && err.requestId === error.request_id && err.serverMessage === error.message);
  assert.deepEqual(events.map(event => event.type), ["delta", "error"]);
});

test("maps the top-level HTTP error before a stream starts", async () => {
  global.fetch = async () => Response.json({ code: "session_busy", message: "session is busy", request_id: "busy" }, { status: 409 });
  await assert.rejects(streamAgentChat(input, () => assert.fail("unexpected event")), err => err instanceof ApiError
    && err.status === 409 && err.code === "session_busy" && err.requestId === "busy");
});

test("rejects an invalid response, malformed event or done for a different session", async () => {
  for (const makeResponse of [
    () => Response.json({}),
    () => streamResponse("event: delta\ndata: {\n\n"),
    () => streamResponse(sse("citation", { citation: { event_id: 9 } })),
    () => streamResponse(sse("citation", { citation: { ...citation, shelf_id: "3" } }) + sse("done", done)),
    () => streamResponse(sse("citation", { citation: { ...citation, levels: 21 } }) + sse("done", done)),
    () => streamResponse(sse("done", { ...done, session_id: 13 })),
  ]) {
    global.fetch = async () => makeResponse();
    await assert.rejects(streamAgentChat(input, () => assert.fail("unexpected event")), err => err.code === "invalid_response");
  }
});

test("treats EOF without done or error as an interruption after the received text", async () => {
  global.fetch = async () => streamResponse(sse("delta", { text: "部分回答" }));
  const events = [];
  await assert.rejects(streamAgentChat(input, event => events.push(event)), err => err.code === "agent_stream_interrupted");
  assert.deepEqual(events, [{ type: "delta", text: "部分回答" }]);
});

test("aborts after 120 seconds without an initial event", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let cancelled = false;
  global.fetch = async () => streamResponse("", { close: false, onCancel: () => { cancelled = true; } });
  const pending = streamAgentChat(input, () => assert.fail("unexpected event"));
  const rejection = assert.rejects(pending, err => err.code === "agent_timeout");
  await new Promise(resolve => setImmediate(resolve));
  t.mock.timers.tick(30_000);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(cancelled, false);
  t.mock.timers.tick(90_000);
  await rejection;
  assert.equal(cancelled, true);
});

test("aborts a stalled answer after 30 seconds without text even if a citation arrives", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let controller;
  global.fetch = async () => new Response(new ReadableStream({
    start(value) {
      controller = value;
      controller.enqueue(encoder.encode(sse("delta", { text: "已经输出" })));
    },
  }), { headers: { "Content-Type": "text/event-stream" } });
  const events = [];
  const pending = streamAgentChat(input, event => events.push(event));
  const rejection = assert.rejects(pending, err => err.code === "agent_stream_interrupted");
  await new Promise(resolve => setImmediate(resolve));
  t.mock.timers.tick(20_000);
  controller.enqueue(encoder.encode(sse("citation", { citation })));
  await new Promise(resolve => setImmediate(resolve));
  t.mock.timers.tick(10_000);
  await rejection;
  assert.deepEqual(events.map(event => event.type), ["delta", "citation"]);
});

test("user cancellation releases the stream and keeps events already delivered", async () => {
  const controller = new AbortController();
  let cancelled = false;
  const events = [];
  global.fetch = async () => streamResponse(sse("delta", { text: "已生成" }), {
    close: false, onCancel: () => { cancelled = true; },
  });
  await assert.rejects(streamAgentChat(input, event => {
    events.push(event);
    controller.abort();
  }, controller.signal), err => err.name === "AbortError");
  assert.equal(cancelled, true);
  assert.deepEqual(events, [{ type: "delta", text: "已生成" }]);
});

test("accepts a done event without attachment_count (older backend builds)", async () => {
  const bareDone = { finish_reason: "stop", citation_count: 0, session_id: 12, message_id: 33 };
  global.fetch = async () => streamResponse(sse("delta", { text: "你好" }) + sse("done", bareDone));
  const events = [];
  const result = await streamAgentChat(input, (event) => events.push(event));
  assert.equal(result.attachment_count, 0);
  assert.equal(events.at(-1).attachment_count, 0);
});

test("backfills attachment_count from trace events when done omits it", async () => {
  const traceEvent = {
    event_id: 9, action: "interaction", started_at: "2026-12-18T09:10:00.000Z", recording_id: 7,
    camera_id: "shelf-cam-1", shelf_id: 3, levels: 3, media_url: null, offset_seconds: 10, thumbnail_url: null,
  };
  const trace = {
    type: "parcel_lost_trace", parcel_no: "000a10c9f1c123", conclusion: "candidates_found",
    anchor: { shelf_id: 3, levels: 3, pickup_code: "8-3-1024", inbound_at: "2026-12-18T09:00:00.000Z" },
    window: { window_start: "2026-12-18T09:00:00.000Z", window_end: "2026-12-18T09:45:00.000Z", window_source: "derived", anchor_outbound_at: "2026-12-18T09:45:00.000Z" },
    persons: [{
      human_id: "person-1", event_count: 1, first_interacted_at: "2026-12-18T09:10:00.000Z",
      last_interacted_at: "2026-12-18T09:10:00.000Z", icon_url: null, icon_source: "none", timeline: [traceEvent],
    }],
    unknown: null, note: "候选人仅供核查。",
  };
  const bareDone = { finish_reason: "stop", citation_count: 1, session_id: 12, message_id: 34 };
  global.fetch = async () => streamResponse(
    sse("delta", { text: "已找到候选人。" }) + sse("trace", { trace }) + sse("done", bareDone));
  const events = [];
  const result = await streamAgentChat(input, (event) => events.push(event));
  assert.equal(result.attachment_count, 1);
  assert.equal(events.at(-1).attachment_count, 1);
});

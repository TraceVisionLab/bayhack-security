import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test, after } from "node:test";
import { pathToFileURL } from "node:url";
import { buildSync } from "esbuild";

const dir = mkdtempSync(join(tmpdir(), "bayhack-monitor-test-"));
const bundle = join(dir, "monitor.mjs");
buildSync({
  stdin: {
    contents: [
      'export { EventFeed, todayWindow, seekSecondsForEvent, seekSecondsForFrame,',
      '  isAnalysisTerminal, mediaSrc, requireEventId } from "../src/api/monitor";',
    ].join("\n"),
    resolveDir: new URL(".", import.meta.url).pathname,
  },
  bundle: true, platform: "node", format: "esm", outfile: bundle,
});
const { EventFeed, todayWindow, seekSecondsForEvent, seekSecondsForFrame, isAnalysisTerminal, mediaSrc, requireEventId } =
  await import(pathToFileURL(bundle).href);

after(() => rmSync(dir, { recursive: true, force: true }));

const ev = (id) => ({ id, action: "in", human_id: null, camera_id: "door-cam-1", started_at: null, ended_at: null, recording_id: id, shelf_id: null, levels: null, duration_ms: null });

function fakeFetch(pages) {
  return async ({ action, cursor }) => {
    const key = `${action ?? "all"}:${cursor ?? ""}`;
    const page = pages[key];
    if (!page) throw new Error(`unexpected fetch ${key}`);
    return { items: page.items.map(ev), next_cursor: page.next_cursor };
  };
}

test("door feed merges in/out streams in id-descending order across pages", async () => {
  const feed = new EventFeed("door", fakeFetch({
    "in:": { items: [10, 7], next_cursor: "7" },
    "in:7": { items: [3], next_cursor: null },
    "out:": { items: [9, 8], next_cursor: "8" },
    "out:8": { items: [1], next_cursor: null },
  }), 2);
  assert.deepEqual((await feed.loadMore()).map((e) => e.id), [10, 9]);
  assert.deepEqual((await feed.loadMore()).map((e) => e.id), [8, 7]);
  assert.deepEqual((await feed.loadMore()).map((e) => e.id), [3, 1]);
  assert.equal(feed.hasMore, false);
  assert.deepEqual(await feed.loadMore(), []);
});

test("shelf and all feeds page through a single stream without gaps", async () => {
  const shelf = new EventFeed("shelf", fakeFetch({
    "interaction:": { items: [5, 4], next_cursor: "4" },
    "interaction:4": { items: [2], next_cursor: null },
  }), 2);
  assert.deepEqual((await shelf.loadMore()).map((e) => e.id), [5, 4]);
  assert.deepEqual((await shelf.loadMore()).map((e) => e.id), [2]);
  assert.equal(shelf.hasMore, false);

  const all = new EventFeed("all", fakeFetch({
    "all:": { items: [11, 9], next_cursor: "9" },
    "all:9": { items: [8], next_cursor: null },
  }), 2);
  assert.deepEqual((await all.loadMore()).map((e) => e.id), [11, 9]);
  assert.deepEqual((await all.loadMore()).map((e) => e.id), [8]);
});

test("todayWindow spans browser-local midnight to next midnight in UTC", () => {
  const now = new Date(2026, 11, 20, 15, 4, 5);
  const start = new Date(now); start.setHours(0, 0, 0, 0);
  const end = new Date(start); end.setDate(end.getDate() + 1);
  assert.deepEqual(todayWindow(now), { time_from: start.toISOString(), time_to: end.toISOString() });
});

test("seek helpers only accept finite non-negative offsets", () => {
  assert.equal(seekSecondsForEvent({ recording: { offset_seconds: 10.083 } }), 10.083);
  assert.equal(seekSecondsForEvent({ recording: { offset_seconds: null } }), null);
  assert.equal(seekSecondsForEvent({ recording: { offset_seconds: -1 } }), null);
  assert.equal(seekSecondsForFrame({ frame_offset_seconds: 300 }), 300);
  assert.equal(seekSecondsForFrame({ frame_offset_seconds: null }), null);
  assert.equal(isAnalysisTerminal({ status: "completed" }), true);
  assert.equal(isAnalysisTerminal({ status: "running" }), false);
  assert.equal(isAnalysisTerminal(null), false);
});

test("mediaSrc resolves server paths against the origin without double prefix", () => {
  assert.equal(mediaSrc("/api/v1/recordings/1/media", "http://localhost:5173"), "http://localhost:5173/api/v1/recordings/1/media");
  assert.equal(mediaSrc(null, "http://localhost:5173"), null);
  assert.equal(mediaSrc("https://cdn.example.com/a.jpg", "http://localhost:5173"), "https://cdn.example.com/a.jpg");
});

test("requireEventId accepts backend integer ids only", () => {
  assert.equal(requireEventId("650"), 650);
  assert.equal(requireEventId(7), 7);
  assert.throws(() => requireEventId("evt_0001"));
  assert.throws(() => requireEventId(0));
});

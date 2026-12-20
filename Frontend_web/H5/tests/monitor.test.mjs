import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { buildSync } from "esbuild";
const { outputFiles } = buildSync({
  stdin: { contents: 'export * from "./src/api/monitor"; export {isMockMode} from "./src/api/client"; export * from "./src/api/agentClient";', resolveDir: process.cwd() },
  platform: "node", format: "esm", bundle: true, write: false,
});
const fetch = global.fetch;
global.window = { location: { href: "http://localhost/" }, localStorage: {getItem: () => '{"mode":"mock"}'} };
const api = await import("data:text/javascript;base64," + Buffer.from(outputFiles[0].contents).toString("base64"));
const { signal } = new AbortController();
afterEach(() => { global.fetch = fetch; });

test("local calendar day includes midnight and excludes the following day", () => {
  const span = api.todayWindow(new Date(2026, 11, 31, 23, 59));
  assert.equal(span.time_from, new Date(2026, 11, 31).toISOString());
  assert.equal(span.time_to, new Date(2027, 0, 1).toISOString());
});

test("query, encoded profile, null event fields and media", async () => {
  const paths = [];
  global.fetch = async path => {
    paths.push(path);
    return Response.json({ person: null, frames: [], video_analysis: null });
  };
  await api.readEvents({ action: "interaction", levels: -1, cursor: "32", human_id: undefined }, signal);
  await api.getProfile("测试/a", signal);
  const detail = await api.getAgentEvent(3, signal);
  assert.equal(detail.person, null);
  assert.equal(api.agentMediaUrl(null, false), null);
  assert.deepEqual(paths, ["/api/v1/events?action=interaction&levels=-1&cursor=32",
    "/api/v1/person-profiles/%E6%B5%8B%E8%AF%95%2Fa", "/api/v1/events/3"]);
});

test("request error and cancellation stay distinct", async () => {
  global.fetch = async () => Response.json({code:"not_found",request_id:"abc"}, { status: 404 });
  await assert.rejects(api.getProfile("x", signal), {status:404,code:"not_found",requestId:"abc"});
  global.fetch = async (_, init) => init.signal.throwIfAborted();
  await assert.rejects(api.getSummary(AbortSignal.abort()), {name:"AbortError"});
});

test("only two fixed roles even with legacy settings and conflicting camera ids", () => {
  assert.equal(api.isMockMode(), false);
  assert.deepEqual(Object.keys(api.cameras), ["door", "shelf"]);
  assert.equal(api.roleOf({ action: "in", camera_id: "shelf-cam-1" }), "door");
  assert.equal(api.roleOf({ action: "out", camera_id: null }), "door");
  assert.equal(api.roleOf({ action: "interaction", camera_id: "door-cam-1" }), "shelf");
});

test("door pages merge by id, retain overflow and retry without losing either stream", async () => {
  const rows = ["out","in","interaction","in","in","out","in","in","in"]
    .map((action,i) => ({ action, id: i+1 })).reverse();
  let fail = false;
  global.fetch = async path => {
    const query = new URL(path,"http://localhost").searchParams;
    const action = query.get("action");
    if (fail && action === "in") throw new Error("offline");
    const matches = rows.filter(e => (!action || e.action === action) && e.id < Number(query.get("cursor") ?? Infinity));
    const items = matches.slice(0, Number(query.get("limit")));
    return Response.json({items, next_cursor: matches.length > items.length ? String(items.at(-1).id) : null});
  };
  const page = await api.eventPage(api.eventStreams("door"), signal, 2);
  fail = true;
  await assert.rejects(api.eventPage(page.next,signal,2), { code: "network_unavailable" });
  fail = false;
  const all = [...page.items];
  let streams = page.next;
  while (streams) {
    const more = await api.eventPage(streams,signal,2);
    all.push(...more.items);
    streams = more.next;
  }
  assert.deepEqual(all, rows.filter(e => e.action !== "interaction"));
  assert.deepEqual((await api.eventPage(api.eventStreams("shelf"), signal)).items, [rows[6]]);
  assert.deepEqual((await api.eventPage(api.eventStreams("all"), signal)).items, rows);
});

import { preparePreviews } from "../scripts/prepare-previews.mjs";
import { mkdtempSync, mkdirSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

test("preview cache refreshes fixed inputs and removes failed or missing clips", t => {
  const dir = mkdtempSync(join(tmpdir(), "station-media-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const root = join(dir, "Frontend_web/H5");
  const data = join(dir, "Backend/data");
  const files = () => readdirSync(join(root,"public/previews")).sort();
  mkdirSync(data, { recursive: true });
  for (const file of ["in.mp4","interaction.mp4","backup.dump"]) writeFileSync(join(data,file),file);
  let calls = 0;
  const convert = bytes => { calls++; return bytes; };
  preparePreviews(root,convert);
  preparePreviews(root,convert);
  assert.equal(calls,2);
  assert.deepEqual(files(),["in.mp4","interaction.mp4"]);
  writeFileSync(join(data,"in.mp4"),"new");
  preparePreviews(root,convert);
  assert.equal(calls,3);
  t.mock.method(console,"warn",()=>{});
  rmSync(join(data,"interaction.mp4"));
  preparePreviews(root,convert);
  assert.deepEqual(files(),["in.mp4"]);
  writeFileSync(join(data,"in.mp4"),"invalid");
  preparePreviews(root,()=>{ throw new Error("decode"); });
  assert.deepEqual(files(),[]);
});

test("both door streams use the same UTC bounds as the summary", async () => {
  const paths = [];
  global.fetch = async url => {
    paths.push(new URL(url, "http://localhost"));
    return Response.json({ items: [], next_cursor: null });
  };
  await api.getSummary(signal);
  const window = Object.fromEntries(paths[0].searchParams);
  const page = await api.eventPage(api.eventStreams("door", window), signal);
  assert.equal(page.next, null);
  assert.deepEqual(paths.slice(1).map(p => p.searchParams.get("action")), ["in", "out"]);
  for (const path of paths.slice(1)) {
    assert.equal(path.searchParams.get("time_from"), window.time_from);
    assert.equal(path.searchParams.get("time_to"), window.time_to);
  }
});

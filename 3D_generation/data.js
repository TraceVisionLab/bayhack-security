// 数据从哪来：后端的只读接口（同源 /api/v1），或者随页面带的回放数据。两种来源给出同一种结构，main.js 不分着处理。
//
// 给出的结构：
//   mode      'api' | 'replay'
//   clock     'absolute'：各路录像有共同时钟，时间线秒数 = 距 origin（毫秒时间戳）多少秒；'inferred'：两段录像各自从 0 秒计时，靠推算对时
//   sessions  有档案号的人的会话。kind：door 进门、shelf 货架前伸手、exit 离开。start、end 是这一路的录像秒数（absolute 下就是时间线秒数）
//   anon      没认出是谁的事件（后端 human_id 为 null）：只在时间线上列出，货架交互点亮那一层，不画人
//   feeds     每路摄像头的录像片段：{ clips: [{ src, t0, duration, src0 }] }，t0 是片段开头在这一路里的秒数；
//             motion 是手持拍摄的那段录像里镜头的运动，src0 是片段从那段录像的第几秒切出来的（不是从它切的就是 null）
//   presences、switches  货架画面里每个人的轨迹、算法跟错人的时刻：只有回放数据有（后端不存位置）
//   events    后端事件详情，按事件号查（关键帧、录像、人物封面）
import { scene as S, api as cfg } from './config.js';
import { sessions as replaySessions, feeds as replayFeeds, presences, switches } from './sessions.js';
import { shelfRun } from './tracks.js';

const API = '/api/v1';
export const query = new URLSearchParams(location.search);

async function get(path, { timeout = 4000 } = {}) {
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), timeout);
  try {
    const res = await fetch(API + path, { signal: ctl.signal, headers: { Accept: 'application/json' } });
    if (res.status === 404) return null;
    if (!res.ok) throw new Error(`${path} → ${res.status}`);
    // 页面放在没有 /api 的静态服务器上时，这个地址可能回一张网页：当成后端不可用
    if (!(res.headers.get('content-type') ?? '').includes('json')) throw new Error(`${path} 回的不是接口数据`);
    return await res.json();
  } finally { clearTimeout(timer); }
}
// 一次最多同时发 n 个请求
async function mapLimit(list, n, fn) {
  const out = new Array(list.length);
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(n, list.length) }, async () => {
    while (next < list.length) { const i = next++; out[i] = await fn(list[i]); }
  }));
  return out;
}

// ---------- 回放数据 ----------
export function replayData(note = null) {
  const feeds = Object.fromEntries(Object.entries(replayFeeds).map(([key, f]) => [key, { clips: [{ src: f.src, t0: 0, duration: f.duration, src0: 0 }], motion: f.motion ?? null }]));
  return { mode: 'replay', clock: 'inferred', origin: null, sessions: replaySessions, anon: [], feeds, presences, switches, events: new Map(), newest: null, anchor: null, seeded: false, note };
}

// ---------- 后端数据 ----------
// 后端事件里的编号对到场景里的哪台摄像头：先查别名表，再看是不是和场景里的编号一样；都对不上就按动作归——进出归门口那台，货架交互归看着那个货架的那台。
// 进出只会落到门口那一路、货架交互只会落到货架那一路：换了场景，同一个编号可能是另一种摄像头
function cameraOf(e, shelfId) {
  const alias = S.aliases?.cameras ?? {}, door = e.action !== 'interaction';
  const fits = (c) => (c.feed === 'door') === door;
  return S.cameras.find((c) => fits(c) && (c.id === e.camera_id || alias[c.id]?.includes(e.camera_id)))
    ?? (door ? S.cameras.find(fits) : S.cameras.find((c) => fits(c) && c.watches === shelfId) ?? S.cameras.find(fits))
    ?? null;
}
// 货架编号：别名表、同名；对不上而场景里只有一个货架，就是它。实在对不上的（known: false）人照样画在头一个货架前，只是不点亮哪一层
function shelfOf(id) {
  const alias = S.aliases?.shelves ?? {};
  const hit = S.shelves.find((s) => s.id === id || alias[s.id]?.includes(id)) ?? (S.shelves.length === 1 ? S.shelves[0] : null);
  return { id: (hit ?? S.shelves[0])?.id ?? null, known: !!hit };
}
const ms = (iso) => Date.parse(iso);

// 从一批事件里挑出要放上时间线的那一段：从 anchor（没给就是最新一条）往前、往后找，相邻两条隔得不超过 gap 秒就算同一批，整批不超过 span 秒
function batchOf(items, anchorId) {
  const list = [...items].sort((a, b) => ms(a.started_at) - ms(b.started_at) || a.id - b.id);
  if (!list.length) return [];
  let at = anchorId == null ? list.length - 1 : list.findIndex((e) => e.id === anchorId);
  if (at < 0) at = list.length - 1;
  let lo = at, hi = at;
  const near = (a, b) => ms(b.started_at) - ms(a.ended_at) <= cfg.gap * 1000;
  const fits = (a, b) => ms(b.ended_at) - ms(a.started_at) <= cfg.span * 1000;
  for (;;) {
    const back = lo > 0 && near(list[lo - 1], list[lo]) && fits(list[lo - 1], list[hi]);
    const fwd = hi < list.length - 1 && near(list[hi], list[hi + 1]) && fits(list[lo], list[hi + 1]);
    if (!back && !fwd) break;
    if (back) lo--;
    if (fwd && fits(list[lo], list[hi + 1])) hi++;
  }
  return list.slice(lo, hi + 1);
}

// 回放上报工具（tools/edge_replay.py）报完会在页面目录下留一份记录：哪几段录像是从自带录像的第几秒切出来的。
// 货架那段是手持拍的，机位视角要照这个跟着镜头动；页面也据此标出这批数据是回放上报的。没有这份记录就当成真实摄像头的数据
async function seedIndex() {
  const index = new Map();
  try {
    const res = await fetch('./replay-seed.json', { cache: 'no-store' });
    if (res.ok) for (const run of (await res.json()).runs ?? []) for (const r of run.recordings ?? []) index.set(`${r.recording_id}@${r.started_at}`, r);
  } catch { /* 没有这份记录 */ }
  return index;
}

async function apiData({ eventId = null } = {}) {
  let anchor = null, note = null;
  if (eventId != null) {
    const found = /^\d+$/.test(String(eventId)) ? await get(`/events/${eventId}`) : null;
    if (found) anchor = found.event; else note = '事件不存在';
  }
  // 最新的一页；带了事件号就取它前后各一批时长以内的事件
  const head = await get('/events?limit=100');
  const newest = head.items[0]?.id ?? null;
  let items = head.items;
  if (anchor) {
    const t = ms(anchor.started_at), iso = (v) => new Date(v).toISOString();
    items = (await get(`/events?limit=100&time_from=${encodeURIComponent(iso(t - cfg.span * 1000))}&time_to=${encodeURIComponent(iso(t + cfg.span * 1000))}`)).items;
    if (!items.some((e) => e.id === anchor.id)) items.push(anchor);
  }
  const batch = batchOf(items, anchor?.id ?? null);
  if (!batch.length) return { ...emptyApi(note), newest };
  const details = await mapLimit(batch, 6, (e) => get(`/events/${e.id}`, { timeout: 8000 }));
  const seeds = await seedIndex();

  // 时间线的 0 秒：这一批里最早的时刻（事件或它的录像）再往前 2 秒，取整秒
  let first = Infinity;
  for (const d of details) if (d) first = Math.min(first, ms(d.event.started_at), d.recording ? ms(d.recording.started_at) : Infinity);
  const origin = Math.floor(first / 1000) * 1000 - 2000;
  const sec = (iso) => (ms(iso) - origin) / 1000;

  const sessions = [], anon = [], feeds = {}, events = new Map();
  let seededClips = 0, clips = 0;
  for (const c of S.cameras) feeds[c.feed] ??= { clips: [], motion: null };
  for (const d of details) {
    if (!d) continue;
    const e = d.event, shelf = e.action === 'interaction' ? shelfOf(e.shelf_id) : null, cam = cameraOf(e, shelf?.id);
    if (!cam || (shelf && !shelf.id)) continue;
    events.set(e.id, d);
    // 事件太短的话画面上一闪就没了：至少按 1 秒画
    const start = sec(e.started_at), end = Math.max(sec(e.ended_at), start + 1);
    const kind = e.action === 'in' ? 'door' : e.action === 'out' ? 'exit' : 'shelf';
    const s = { id: `e${e.id}`, eid: e.id, feed: cam.feed, camera: cam.id, kind, start, end, person: e.human_id, who: e.human_id, profile: e.human_id };
    if (kind === 'shelf') {
      Object.assign(s, { shelf: shelf.id, shelfRaw: e.shelf_id, level: e.levels, known: shelf.known && e.levels >= 1 && e.levels <= S.shelfSpec.levels.length, identity: e.human_id ? 'matched' : 'unmatched',
        frames: (d.frames ?? []).filter((f) => f.image_available).map((f) => ({ index: f.frame_index, t: sec(f.captured_at), url: f.image_url })) });
    }
    (e.human_id ? sessions : anon).push(s);
    const r = d.recording;
    if (r?.media_available && r.media_url) {
      const seed = seeds.get(`${r.id}@${r.started_at}`);
      feeds[cam.feed].clips.push({ src: r.media_url, t0: sec(r.started_at), duration: r.duration_ms / 1000, eid: e.id, person: e.human_id, src0: seed?.src0 ?? null });
      clips++;
      if (seed) seededClips++;
    }
  }
  for (const f of Object.values(feeds)) f.clips.sort((a, b) => a.t0 - b.t0);
  // 货架那一路的片段是从自带的手持录像里切的：镜头运动照原录像的那一段走
  for (const c of S.cameras) if (c.moving && feeds[c.feed].clips.some((x) => x.src0 != null)) feeds[c.feed].motion = shelfRun.camera ?? null;
  sessions.sort((a, b) => a.start - b.start);
  anon.sort((a, b) => a.start - b.start);
  return { mode: 'api', clock: 'absolute', origin, sessions, anon, feeds, presences: [], switches: [], events, newest, anchor: anchor?.id ?? null, seeded: clips > 0 && seededClips === clips, note };
}
function emptyApi(note = null) {
  const feeds = {};
  for (const c of S.cameras) feeds[c.feed] ??= { clips: [], motion: null };
  return { mode: 'api', clock: 'absolute', origin: Date.now(), sessions: [], anon: [], feeds, presences: [], switches: [], events: new Map(), newest: null, anchor: null, seeded: false, note };
}

// source：'api' 只用后端（没有事件就是一条空的时间线，等事件来）；'replay' 只用回放；不指定：先试后端，连不上或者还没有事件就用回放
export async function loadData({ source = null, eventId = null } = {}) {
  if (source === 'replay') return replayData();
  try {
    const d = await apiData({ eventId });
    if (d.sessions.length || d.anon.length || source === 'api') return d;
    return { ...replayData(d.note ?? '后端还没有事件'), newest: d.newest };
  } catch (err) {
    if (source === 'api') return { ...emptyApi('后端连不上'), down: true };
    return replayData('后端连不上');
  }
}

// 轮询用：后端最新一条事件的编号（没有事件是 null）
export async function newestEventId() {
  return (await get('/events?limit=1', { timeout: 3000 })).items[0]?.id ?? null;
}
// 单号查包裹：没登记返回 null
export const findParcel = (no) => get(`/parcels/${encodeURIComponent(no)}`);

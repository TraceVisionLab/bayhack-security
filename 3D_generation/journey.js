// 把两个摄像头的会话拼成每个人的行程，并放到同一条时间轴上。这里只有算术，不碰画面

export const WALK = 1.3;   // 正常步行速度，米／秒
export const WAIT_AT = 0.6; // 中途有停留时，示意的停留点在没拍到那段路的几成处（没有依据，只为了画出来）
export const STEP_ASIDE = 0.7; // 停留时让到路线旁边多远，米：后面进门的人走的是同一条路，不能从他身上穿过去

// 同一档案号的会话归成一个人；没认出档案的轨迹各算一个人。
// presences 是货架摄像头画面里出现过的每个人（seen：被跟着的各段，pts：位置）：有的人在画面里，却没有取件会话。
// door、shelf 是头一次进门、头一次取件，exit 是最后一次离开，all 是这个人的全部会话
export function groupPeople(sessions, presences = []) {
  const map = new Map();
  const get = (key, profile) => {
    if (!map.has(key)) map.set(key, { key, profile: profile ?? null, door: null, shelf: null, exit: null, all: [], seen: null });
    return map.get(key);
  };
  for (const s of sessions) {
    const p = get(s.who ?? s.profile ?? s.person, s.profile);
    p.all.push(s);
    if (s.kind === 'door') p.door ??= s;
    if (s.kind === 'shelf') p.shelf ??= s;
    if (s.kind === 'exit') p.exit = s;
  }
  for (const q of presences) get(q.key, q.profile).seen = q;
  return [...map.values()];
}

// 这个人在货架摄像头画面里被跟着的各段 [起, 止]（录像秒数）。只有会话、没有轨迹的，就拿会话那一段当
export const spansOf = (p) => p.seen?.seen ?? (p.shelf ? [p.shelf.seen ?? [p.shelf.start, p.shelf.end]] : null);

// 在货架前的结论。picked：有取件会话；review：没有会话，可中间有一段被挡住没跟上，这段里伸没伸手看不到，要人看一眼；
// passby：从头到尾都跟着，没有取件动作
export function shelfVerdict(p) {
  const spans = spansOf(p);
  if (!spans) return null;
  if (p.shelf) return 'picked';
  const hidden = spans.slice(1).reduce((sum, s, i) => sum + s[0] - spans[i][1], 0);
  return hidden >= 1 ? 'review' : 'passby';
}

// 货架录像比门口录像晚几秒开始。两段录像没有共同时钟，只能推：同一个人先过门口、再进货架画面，
// 中间至少要走完没人拍到的那段路（blindOf 给出米数，按正常步速）。取让每个人都来得及的最小值，
// 也就是假设间隔最紧的那个人是直接走过去的，这个人就是对时的基准
export function autoOffset(people, blindOf) {
  let need = -Infinity, anchor = null;
  for (const p of people) {
    const spans = spansOf(p);
    if (!p.door || !spans) continue;
    const d = p.door.end + blindOf(p) / WALK - spans[0][0];
    if (d > need) { need = d; anchor = p; }
  }
  return anchor ? { delta: Math.round(need * 10) / 10, anchor } : { delta: 0, anchor: null };
}

// 每段录像的 0 秒落在时间线的哪一秒
export const clockFrom = (delta) => ({ door: Math.max(0, -delta), shelf: Math.max(0, delta) });

// 一个人的各个时刻（时间线上的秒数）：门口画面里的起止、货架画面里被跟着的各段（spans）和头尾、伸手取件的起止、两路之间的间隔
export function timesOf(p, clock) {
  const t = {}, spans = spansOf(p);
  if (p.door) { t.door0 = p.door.start + clock.door; t.door1 = p.door.end + clock.door; }
  if (spans) {
    t.spans = spans.map(([a, b]) => [a + clock.shelf, b + clock.shelf]);
    t.seen0 = t.spans[0][0]; t.seen1 = t.spans[t.spans.length - 1][1];
  }
  if (p.shelf) { t.reach0 = p.shelf.start + clock.shelf; t.reach1 = p.shelf.end + clock.shelf; }
  if (p.door && spans) t.gap = t.seen0 - t.door1;
  return t;
}

// 时间线走到 T 时这个人在哪一段、这一段走了几成。
// door：门口摄像头拍着；blind：两路都没拍到，位置是推算的；
// shelf：在货架摄像头的画面里。reach 是正伸手取件（rk：取件过了几成），hidden 是这一刻被挡住没跟上、位置是前后两段连出来的；
// lost：只在门口拍到的人，进门后再没有记录
export function stateAt(p, t, T, lostFor = 1.6) {
  const k = (a, b) => (b > a ? Math.min(1, Math.max(0, (T - a) / (b - a))) : 1);
  if (p.door && T >= t.door0 && T < t.door1) return { phase: 'door', k: k(t.door0, t.door1) };
  if (t.spans) {
    if (T >= t.seen0 && T <= t.seen1) {
      const reach = !!p.shelf && T >= t.reach0 && T <= t.reach1;
      return { phase: 'shelf', k: k(t.seen0, t.seen1), reach, rk: reach ? k(t.reach0, t.reach1) : 0, hidden: !t.spans.some(([a, b]) => T >= a && T <= b) };
    }
    if (p.door && T >= t.door1 && T < t.seen0) return { phase: 'blind', k: k(t.door1, t.seen0) };
  } else if (p.door && T >= t.door1 && T < t.door1 + lostFor) return { phase: 'lost', k: k(t.door1, t.door1 + lostFor) };
  return null;
}

// 用间隔判断没拍到的那段路是怎么走的。blind：这段路的米数
// direct：间隔和直接走过去差不多；dwell：间隔明显更长，中途有停留；impossible：间隔太短走不到，说明对时不对
export function gapStats(t, blind) {
  if (t.gap == null) return null;
  const direct = blind / WALK;
  const verdict = t.gap < blind / 2.5 ? 'impossible' : t.gap <= direct * 1.6 + 0.5 ? 'direct' : 'dwell';
  return { gap: t.gap, blind, direct, extra: t.gap - direct, verdict };
}

// 没拍到的那段：时间过了 k（0–1）时，路走了几成（s）、是不是停着（waiting）、让到路边几成（aside，0–1）。
// 直接走的匀速走完；中途有停留的，先按正常步速走到示意的停留点（waitAt，路的几成处），让到路边，
// 等到剩下的路刚好够按正常步速走进货架画面，再回到路上动身。让开、回来各用 0.7 秒，算在停留的时间里
export function blindProgress(stats, k, waitAt = WAIT_AT) {
  if (!stats || stats.verdict !== 'dwell') return { s: k, waiting: false, aside: 0 };
  const a = (waitAt * stats.direct) / stats.gap, b = ((1 - waitAt) * stats.direct) / stats.gap;
  if (k < a) return { s: (k / a) * waitAt, waiting: false, aside: 0 };
  if (k > 1 - b) return { s: waitAt + ((k - (1 - b)) / b) * (1 - waitAt), waiting: false, aside: 0 };
  const ramp = Math.min(0.7, stats.extra / 2) / stats.gap;
  const u = ramp > 0 ? Math.min(1, Math.min(k - a, 1 - b - k) / ramp) : 1;
  return { s: waitAt, waiting: true, aside: u * u * (3 - 2 * u) };
}

// ---------- 各路摄像头有共同时钟时（后端数据） ----------
// 一个人的行程就是摄像头拍到的各段按时间排（legs）：in 进门、reach 货架前伸手、out 离开；a、b 是时间线秒数。
// 后端只有事件，没有位置：两段之间人在哪是推算的
export const legsOf = (p) => p.all
  .map((s) => ({ kind: s.kind === 'door' ? 'in' : s.kind === 'exit' ? 'out' : 'reach', a: s.start, b: s.end, session: s }))
  .sort((x, y) => x.a - y.a);

// 和 timesOf 一样的各个时刻，从 legs 算。gap：进门到之后头一次在货架前被拍到隔了多久，gapTo 是那一段
export function timesOfLegs(legs) {
  const t = { legs, first: legs[0].a, last: legs[legs.length - 1].b };
  const enter = legs.find((l) => l.kind === 'in'), reaches = legs.filter((l) => l.kind === 'reach');
  if (enter) { t.door0 = enter.a; t.door1 = enter.b; }
  if (reaches.length) {
    t.spans = reaches.map((l) => [l.a, l.b]);
    t.seen0 = t.reach0 = reaches[0].a; t.reach1 = reaches[0].b; t.seen1 = reaches[reaches.length - 1].b;
  }
  const next = enter && reaches.find((l) => l.a >= enter.b);
  if (next) { t.gap = next.a - enter.b; t.gapTo = next; }
  return t;
}

// 时间线走到 T 时这个人在哪一段。in、out、reach：摄像头正拍着（k：这一段过了几成）；
// between：前后两段（from、to）之间，位置是推算的；lost：只拍到进门，之后再没有记录。
// 离开之后、下一次进门之前人在门外，不画
export function legState(legs, T, lostFor = 1.6) {
  const k = (a, b) => (b > a ? Math.min(1, Math.max(0, (T - a) / (b - a))) : 1);
  for (let i = 0; i < legs.length; i++) {
    const L = legs[i], N = legs[i + 1];
    if (T >= L.a && T <= L.b) return { phase: L.kind, k: k(L.a, L.b), leg: L };
    if (N && T > L.b && T < N.a) return L.kind === 'out' || N.kind === 'in' ? null : { phase: 'between', k: k(L.b, N.a), from: L, to: N };
  }
  const last = legs[legs.length - 1];
  if (last.kind === 'in' && T > last.b && T < last.b + lostFor) return { phase: 'lost', k: k(last.b, last.b + lostFor), leg: last };
  return null;
}

// 两段之间从一处走到另一处，尽量晚动身：先在原地等，等到剩下的时间刚好够按正常步速走过去。
// gap：两段隔了几秒，travel：这段路按正常步速要走几秒，k：间隔过了几成。s 是路走了几成
export function lateDepart(gap, travel, k) {
  if (gap <= 0 || travel >= gap) return { s: k, waiting: false };
  const start = 1 - travel / gap;
  return k < start ? { s: 0, waiting: true } : { s: (k - start) / (1 - start), waiting: false };
}

// 拍到进门、没在货架前被拍到、接着又拍到离开：往里走一小段，等着，再走回门口。
// reach：往里最多走几秒（按正常步速）。s 是往里走了几成，back 是正往回走
export function outAndBack(gap, reach, k) {
  const leg = Math.min(gap / 2, reach), u = k * gap;
  if (u < leg) return { s: u / reach, waiting: false, back: false };
  if (u > gap - leg) return { s: (gap - u) / reach, waiting: false, back: true };
  return { s: leg / reach, waiting: true, back: false };
}

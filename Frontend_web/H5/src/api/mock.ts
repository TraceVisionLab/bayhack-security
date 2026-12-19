// Mock backend: deterministic sample data shaped exactly like the real API
// responses. Swap `mode` to "real" in Profile →Settings and the same service
// functions in ./client.ts hit /api/v1 instead. Reviews created in mock mode
// persist to localStorage so the flow feels real across reloads.

import { ApiError } from "./errors";
import type {
  AlarmMessage, Camera, Conversation, DeviceGroup, EventBundle, EventList, Evidence,
  Message, Plan, Query, Recording, Review, Run, StationEvent, ToolCall, ToolName, User,
} from "./types";

export const mockUser: User = {
  user_id: "u_admin_01",
  display_name: "值班员 · 李岚",
  role: "站点值班员",
  status: "active",
};

export const mockGroups: DeviceGroup[] = [
  { group_id: "grp_campus", name: "校园驿站" },
  { group_id: "grp_perimeter", name: "园区周界" },
];

export const mockCameras: Camera[] = [
  {
    camera_id: "cam_front_door", name: "驿站前门", group_id: "grp_campus",
    online: "online", last_seen_at: null, model: "BayHack PTZ-X2", firmware: "v4.2.1",
    ip: "192.168.8.21", ptz: true, signal_dbm: -52, storage_pct: 63,
    zones: [
      { zone_id: "zone_entrance", name: "入口区" },
      { zone_id: "zone_entrance_door", name: "前门外侧" },
    ],
  },
  {
    camera_id: "cam_pickup", name: "取件柜区", group_id: "grp_campus",
    online: "online", last_seen_at: null, model: "BayHack Dome-Dome S", firmware: "v4.2.1",
    ip: "192.168.8.22", ptz: false, signal_dbm: -58, storage_pct: 41,
    zones: [{ zone_id: "zone_pickup", name: "取件柜区" }],
  },
  {
    camera_id: "cam_shelf_a", name: "A 区货架通道", group_id: "grp_campus",
    online: "online", last_seen_at: null, model: "BayHack Bullet-B4", firmware: "v4.1.9",
    ip: "192.168.8.23", ptz: false, signal_dbm: -61, storage_pct: 78,
    zones: [
      { zone_id: "zone_shelf_a", name: "A 区货架" },
      { zone_id: "zone_shelf_b", name: "B 区货架" },
    ],
  },
  {
    camera_id: "cam_service", name: "服务台前", group_id: "grp_campus",
    online: "online", last_seen_at: null, model: "BayHack Dome-Dome S", firmware: "v4.2.0",
    ip: "192.168.8.24", ptz: true, signal_dbm: -55, storage_pct: 29,
    zones: [{ zone_id: "zone_service", name: "服务台" }],
  },
  {
    camera_id: "cam_yard", name: "院内通道", group_id: "grp_perimeter",
    online: "online", last_seen_at: null, model: "BayHack Bullet-B4", firmware: "v4.1.9",
    ip: "192.168.8.31", ptz: false, signal_dbm: -66, storage_pct: 85,
    zones: [{ zone_id: "zone_yard", name: "院内通道" }],
  },
  {
    camera_id: "cam_billboard", name: "基地外宣传栏", group_id: "grp_perimeter",
    online: "offline", last_seen_at: "2026-09-17T17:19:39+08:00", model: "BayHack Bullet-B2",
    firmware: "v3.9.4", ip: "192.168.8.32", ptz: false, signal_dbm: null, storage_pct: 92,
    zones: [{ zone_id: "zone_billboard", name: "宣传栏外侧" }],
  },
  {
    camera_id: "cam_unit_140", name: "140-161 单元口", group_id: "grp_perimeter",
    online: "offline", last_seen_at: "2026-09-17T17:19:35+08:00", model: "BayHack Bullet-B2",
    firmware: "v3.9.4", ip: "192.168.8.33", ptz: false, signal_dbm: null, storage_pct: 12,
    zones: [{ zone_id: "zone_unit", name: "单元口" }],
  },
];

const REC_MAIN = "rec_20260917_morning";
const REC_YARD = "rec_20260917_yard";

export const mockRecordings: Recording[] = [
  {
    recording_id: REC_MAIN, camera_id: "cam_shelf_a", config_version: "cfg_v12",
    source_mode: "prerecorded", started_at: "2026-09-17T12:28:00+08:00",
    duration_ms: 1000 * 60 * 14, media_status: "available",
    created_at: "2026-09-17T12:42:10+08:00", publication_status: "published",
  },
  {
    recording_id: REC_YARD, camera_id: "cam_yard", config_version: "cfg_v12",
    source_mode: "prerecorded", started_at: "2026-09-17T08:02:00+08:00",
    duration_ms: 1000 * 60 * 9, media_status: "available",
    created_at: "2026-09-17T08:11:20+08:00", publication_status: "published",
  },
  {
    recording_id: "rec_20260916_evening", camera_id: "cam_pickup", config_version: "cfg_v12",
    source_mode: "mock", started_at: "2026-09-16T18:00:00+08:00",
    duration_ms: 1000 * 60 * 22, media_status: "available",
    created_at: "2026-09-16T18:23:00+08:00", publication_status: "published",
  },
];

function ev(partial: StationEvent): StationEvent {
  return partial;
}

const EVIDENCE_BY_EVENT = new Map<string, Evidence[]>();

function frames(eventId: string, start: number, labels: string[]): string[] {
  const ids = labels.map((_, i) => `ev_${eventId}_f${i + 1}`);
  EVIDENCE_BY_EVENT.set(eventId, labels.map((label, i) => ({
    evidence_id: ids[i],
    event_id: eventId,
    offset_ms: start + Math.round((i * (labels.length > 1 ? 1800 : 0))),
    media_status: "available" as const,
    media_url: null,
    label,
  })));
  return ids;
}

export const mockEvents: StationEvent[] = [
  ev({
    event_id: "evt_0001", recording_id: REC_MAIN, zone_id: "zone_shelf_a",
    track_key: "trk_001", person_id: "P001", event_type: "shelf_interaction", shelf_level: 3,
    observation_status: "candidate", start_offset_ms: 5700, end_offset_ms: 8500,
    detection_source: "automatic",
    summary: "P001 · 人物未确定,在货架 A 第 3 层伸手(5.7s)。",
    evidence_ids: frames("evt_0001", 5700, ["伸手接近第 3 层包裹", "手部接触包裹", "取出后转身"]),
  }),
  ev({
    event_id: "evt_0002", recording_id: REC_MAIN, zone_id: "zone_shelf_a",
    track_key: "trk_004", person_id: "P004", event_type: "shelf_interaction", shelf_level: 3,
    observation_status: "candidate", start_offset_ms: 17200, end_offset_ms: 22700,
    detection_source: "automatic",
    summary: "P004 · 档案 G0004 在货架 A 第 3 层伸手(17.2s),同档案曾在门口出现(d01)。",
    evidence_ids: frames("evt_0002", 17200, ["进入 A 区货架通道", "第 3 层取放动作", "持件离开画面"]),
  }),
  ev({
    event_id: "evt_0003", recording_id: REC_MAIN, zone_id: "zone_entrance",
    track_key: "trk_004", person_id: "P004", event_type: "enter_zone",
    observation_status: "observed", start_offset_ms: 6600, end_offset_ms: 10200,
    detection_source: "automatic",
    summary: "档案 G0004 从园区入口进入,随身携带纸箱,在入口停留约 36 秒并多次查看手机。",
    evidence_ids: frames("evt_0003", 6600, ["入口出现", "停留查看手机"]),
  }),
  ev({
    event_id: "evt_0004", recording_id: REC_MAIN, zone_id: "zone_pickup",
    track_key: "trk_001", person_id: "P001", event_type: "dwell",
    observation_status: "candidate", start_offset_ms: 24000, end_offset_ms: 31200,
    detection_source: "automatic",
    summary: "取件柜区第三排出现货架交互候选,存在长时间停留,需人工核查。",
    evidence_ids: frames("evt_0004", 24000, ["第三排停留", "弯腰取件动作"]),
  }),
  ev({
    event_id: "evt_0005", recording_id: REC_MAIN, zone_id: "zone_shelf_b",
    track_key: "trk_007", person_id: null, event_type: "shelf_interaction", shelf_level: 1,
    observation_status: "candidate", start_offset_ms: 98000, end_offset_ms: 101500,
    detection_source: "automatic",
    summary: "B 区货架第 1 层出现短时交互候选,画面被货架遮挡,建议补充相邻镜头。",
    evidence_ids: frames("evt_0005", 98000, ["第 1 层短时交互"]),
  }),
  ev({
    event_id: "evt_0006", recording_id: REC_MAIN, zone_id: "zone_service",
    track_key: "trk_004", person_id: "P004", event_type: "dwell",
    observation_status: "observed", start_offset_ms: 154000, end_offset_ms: 182000,
    detection_source: "automatic",
    summary: "服务台前办理取件,停留约 48 秒;柜台内侧出现包裹交接候选画面。",
    evidence_ids: frames("evt_0006", 154000, ["服务台前停留", "包裹交接候选"]),
  }),
  ev({
    event_id: "evt_0007", recording_id: REC_MAIN, zone_id: "zone_shelf_a",
    track_key: "trk_002", person_id: "P002", event_type: "leave_zone",
    observation_status: "observed", start_offset_ms: 260000, end_offset_ms: 264000,
    detection_source: "manual",
    summary: "人员离开 A 区货架通道,方向朝取件柜区。",
    evidence_ids: frames("evt_0007", 260000, ["通道尽头离开"]),
  }),
  ev({
    event_id: "evt_0008", recording_id: REC_YARD, zone_id: "zone_yard",
    track_key: "trk_009", person_id: null, event_type: "enter_zone",
    observation_status: "observed", start_offset_ms: 42000, end_offset_ms: 48000,
    detection_source: "automatic",
    summary: "车辆驶入院内通道并在宣传栏前停靠,人员下车进入驿站。",
    evidence_ids: frames("evt_0008", 42000, ["车辆驶入", "人员下车"]),
  }),
  ev({
    event_id: "evt_0009", recording_id: "rec_20260916_evening", zone_id: "zone_pickup",
    track_key: "trk_101", person_id: "P101", event_type: "shelf_interaction", shelf_level: 2,
    observation_status: "observed", start_offset_ms: 33000, end_offset_ms: 39000,
    detection_source: "mock",
    summary: "历史分析:人员在取件柜区第二排取件,已确认为收件人本人,无异常。",
    evidence_ids: frames("evt_0009", 33000, ["第二排取件"]),
  }),
];

export function mockListEvents(scope: Query): EventList {
  const inRange = mockEvents.filter((e) =>
    e.recording_id === scope.recording_id &&
    e.zone_id === scope.zone_id &&
    e.end_offset_ms >= scope.start_offset_ms &&
    e.start_offset_ms <= scope.end_offset_ms);
  return {
    query: scope,
    query_status: inRange.length ? "matched" : "no_detections",
    events: inRange.sort((a, b) => a.start_offset_ms - b.start_offset_ms),
  };
}

export function mockGetEvent(eventId: string): EventBundle {
  const event = mockEvents.find((e) => e.event_id === eventId);
  if (!event) throw new ApiError(404, "not_found");
  return { event, evidence: EVIDENCE_BY_EVENT.get(eventId) ?? [] };
}

export const mockAlarms: AlarmMessage[] = [
  {
    message_id: "alm_01", camera_id: "cam_shelf_a", title: "货架交互候选",
    detail: "P001 · 人物未确定,在货架 A 第 3 层伸手,需人工核查。",
    level: "warning", event_id: "evt_0001", created_at: "2026-09-17T12:40:12+08:00", read: false,
  },
  {
    message_id: "alm_02", camera_id: "cam_billboard", title: "设备离线",
    detail: "基地外宣传栏已离线,最后心跳 09-17 17:19:39。",
    level: "critical", event_id: null, created_at: "2026-09-17T17:20:01+08:00", read: false,
  },
  {
    message_id: "alm_03", camera_id: "cam_pickup", title: "区域停留过久",
    detail: "取件柜区第三排停留超过阈值(7.2s)。",
    level: "info", event_id: "evt_0004", created_at: "2026-09-17T12:41:03+08:00", read: true,
  },
  {
    message_id: "alm_04", camera_id: "cam_yard", title: "车辆进入院内通道",
    detail: "车辆驶入并停靠在宣传栏前。",
    level: "info", event_id: "evt_0008", created_at: "2026-09-17T08:03:10+08:00", read: true,
  },
];

const REVIEW_STORE_KEY = "bayhack.mock.reviews";

const seedReviews: Review[] = [
  {
    review_id: "rev_seed_1", event_id: "evt_0002",
    query: { recording_id: REC_MAIN, camera_id: "cam_shelf_a", zone_id: "zone_shelf_a", start_offset_ms: 0, end_offset_ms: 840000 },
    decision: "confirmed", note: "已核对取件记录,确认为收件人本人取件,无异常。",
    reviewer_id: "u_admin_01", created_at: "2026-09-17T12:52:00+08:00",
  },
  {
    review_id: "rev_seed_2", event_id: "evt_0005",
    query: { recording_id: REC_MAIN, camera_id: "cam_shelf_a", zone_id: "zone_shelf_b", start_offset_ms: 0, end_offset_ms: 840000 },
    decision: "uncertain", note: "货架遮挡严重,需补充相邻镜头后再判断。",
    reviewer_id: "u_admin_01", created_at: "2026-09-17T13:05:00+08:00",
  },
  {
    review_id: "rev_seed_3", event_id: "evt_0009",
    query: { recording_id: "rec_20260916_evening", camera_id: "cam_pickup", zone_id: "zone_pickup", start_offset_ms: 0, end_offset_ms: 1320000 },
    decision: "dismissed", note: "反光造成的误检,已排除。",
    reviewer_id: "u_admin_01", created_at: "2026-09-16T18:40:00+08:00",
  },
];

export function readMockReviews(): Review[] {
  try {
    const raw = window.localStorage.getItem(REVIEW_STORE_KEY);
    if (raw) {
      const saved = JSON.parse(raw) as Review[];
      if (Array.isArray(saved)) return saved;
    }
  } catch { /* fall through to seed */ }
  return seedReviews;
}

export function mockCreateReview(input: {
  eventId: string; decision: Review["decision"]; note: string | null; query: Query;
}): Review {
  const review: Review = {
    review_id: `rev_${crypto.randomUUID().replace(/-/g, "").slice(0, 12)}`,
    event_id: input.eventId,
    query: input.query,
    decision: input.decision,
    note: input.note,
    reviewer_id: mockUser.user_id,
    created_at: new Date().toISOString(),
  };
  const next = [review, ...readMockReviews()];
  try { window.localStorage.setItem(REVIEW_STORE_KEY, JSON.stringify(next)); } catch { /* noop */ }
  return review;
}

// --- AI trace mock -----------------------------------------------------------

const mockConversations: Conversation[] = [
  { conversation_id: "conv_seed_1", created_at: "2026-09-17T12:30:00+08:00" },
];
const mockMessages: Message[] = [
  {
    message_id: "msg_seed_1", conversation_id: "conv_seed_1", role: "user",
    content: "这段录像里有哪些人物活动？", run_id: null, created_at: "2026-09-17T12:30:27+08:00",
  },
  {
    message_id: "msg_seed_2", conversation_id: "conv_seed_1", role: "assistant",
    content: "已核对入口区与取件柜区的 4 条事件,其中 2 条为待人工核查候选。",
    run_id: "run_seed_1", created_at: "2026-09-17T12:31:05+08:00",
  },
];
interface MockRunState {
  final: Run;
  calls: ToolCall[];
  next: number;
  polls: number;
  base: number;
  status: "running" | "completed" | "stopped";
  result: Run | null;
}
const mockRunStates = new Map<string, MockRunState>();
// Scripted tool calls of a mock run; each poll reveals one or two more until all are done.
const MOCK_TOOL_PLAN: ToolName[] = ["load_skill", "read_recording", "search_events", "get_event", "get_evidence"];

export function mockListConversations(): { items: Conversation[]; next_cursor: string | null } {
  return { items: mockConversations, next_cursor: null };
}

export function mockListMessages(conversationId: string): { items: Message[]; next_cursor: string | null } {
  return { items: mockMessages.filter((m) => m.conversation_id === conversationId), next_cursor: null };
}

export function mockCreateMessage(conversationId: string, messageId: string, content: string): Message {
  const message: Message = {
    message_id: messageId, conversation_id: conversationId, role: "user",
    content, run_id: null, created_at: new Date().toISOString(),
  };
  mockMessages.push(message);
  if (!mockConversations.some((c) => c.conversation_id === conversationId)) {
    mockConversations.unshift({ conversation_id: conversationId, created_at: new Date().toISOString() });
  }
  return message;
}

export function mockCreatePlan(scope: Query): Plan {
  return {
    query: scope,
    query_text: "在所选录像与区域范围内检索人物活动事件,读取关键帧并形成可核查结论。",
    steps: [
      "核对录像来源与索引覆盖",
      "在指定区域内检索事件",
      "读取命中的关键帧证据",
      "汇总结论与待核查项",
    ],
  };
}

function mockProgress(state: MockRunState, running: boolean): ToolCall[] {
  return state.calls.slice(0, state.next).map((call, i) => {
    const started = state.base + i * 380;
    if (running && i === state.next - 1) {
      return { ...call, status: "running" as const, started_at: new Date(started).toISOString(), finished_at: null };
    }
    return {
      ...call, status: "completed" as const,
      started_at: new Date(started).toISOString(), finished_at: new Date(started + 320).toISOString(),
    };
  });
}

export function mockStartRun(runId: string, inputMessageId: string, plan: Plan): Run {
  const scope = plan.query;
  const events = mockEvents.filter((e) => e.recording_id === scope.recording_id && e.zone_id === scope.zone_id);
  const candidates = events.filter((e) => e.observation_status === "candidate");
  const references = events.flatMap((e) =>
    (EVIDENCE_BY_EVENT.get(e.event_id) ?? []).map((ev) => ({
      event_id: e.event_id, evidence_id: ev.evidence_id, offset_ms: ev.offset_ms, media_status: ev.media_status,
    })));
  const base = Date.now();
  // Built up front, revealed step by step from mockGetRun.
  const final: Run = {
    run_id: runId,
    conversation_id: "",
    input_message_id: inputMessageId,
    status: "completed",
    plan,
    summary: events.length
      ? `在所选范围内命中 ${events.length} 条区域事件,其中 ${candidates.length} 条仍需人工核查。`
      : "所选区域在录像覆盖范围内没有匹配事件,可降低查询范围或更换区域后重试。",
    references,
    cards: {
      version: 1,
      run_id: runId,
      query: scope,
      cards: [
        {
          kind: "run_summary",
          title: "核查结论",
          summary: events.length
            ? `共 ${events.length} 条事件,${candidates.length} 条待人工核查。以下按时间顺序列出可直接定位的关键帧。`
            : "覆盖范围内没有匹配事件。",
          references,
        },
        ...events.map((e) => ({
          kind: "event_evidence" as const,
          title: e.summary ?? "事件",
          event_id: e.event_id,
          event_type: e.event_type,
          observation_status: e.observation_status,
          detection_source: e.detection_source,
          start_offset_ms: e.start_offset_ms,
          end_offset_ms: e.end_offset_ms,
          evidence: references.filter((r) => r.event_id === e.event_id),
        })),
        ...(events.length ? [] : [{
          kind: "coverage_gap" as const,
          title: "覆盖提示",
          gap: "no_matches" as const,
          detail: "录像已建立索引,但该区域在当前范围内没有检测到事件。",
          eligible_event_count: 0,
          indexed_event_count: 0,
        }]),
      ],
    },
    error: null,
    created_at: new Date(base).toISOString(),
    finished_at: new Date(base).toISOString(),
  };
  const calls: ToolCall[] = MOCK_TOOL_PLAN.map((tool, i) => ({
    call_id: `${runId}_call_${i + 1}`,
    sequence: i + 1,
    tool,
    status: "running",
    started_at: new Date(base + i * 380).toISOString(),
    finished_at: null,
  }));
  const state: MockRunState = { final, calls, next: 2, polls: 0, base, status: "running", result: null };
  mockRunStates.set(runId, state);
  return {
    ...final, status: "running", summary: null, references: [], cards: null, error: null,
    finished_at: null, progress: mockProgress(state, true),
  };
}

export function mockGetRun(runId: string): Run {
  const state = mockRunStates.get(runId);
  if (!state) throw new ApiError(404, "not_found");
  if (state.status !== "running" && state.result) return state.result;
  // 1, 1, 2 calls per poll: roughly three polls until the scripted run finishes.
  state.next = Math.min(state.calls.length, state.next + (state.polls < 2 ? 1 : 2));
  state.polls += 1;
  if (state.next >= state.calls.length) {
    const result: Run = {
      ...state.final,
      finished_at: new Date(state.base + state.polls * 400).toISOString(),
      progress: mockProgress(state, false),
    };
    state.result = result;
    state.status = "completed";
    return result;
  }
  return {
    ...state.final, status: "running", summary: null, references: [], cards: null, error: null,
    finished_at: null, progress: mockProgress(state, true),
  };
}

export function mockStopRun(runId: string): Run {
  const state = mockRunStates.get(runId);
  if (!state) throw new ApiError(404, "not_found");
  if (state.result) return state.result;
  const finishedAt = new Date().toISOString();
  const progress = state.calls.slice(0, state.next).map((call, i) => (
    i === state.next - 1
      ? { ...call, status: "cancelled" as const, finished_at: finishedAt }
      : { ...call, status: "completed" as const, finished_at: call.finished_at ?? finishedAt }
  ));
  const stopped: Run = {
    ...state.final,
    status: "stopped",
    summary: null,
    references: [],
    cards: {
      version: 1,
      run_id: runId,
      query: state.final.plan.query,
      cards: [{
        kind: "run_status",
        title: "核查已停止",
        status: "stopped",
        detail: "已停止本次核查,已读取的内容不再继续整理。",
      }],
    },
    error: null,
    finished_at: finishedAt,
    progress,
  };
  state.result = stopped;
  state.status = "stopped";
  return stopped;
}
export const MAIN_RECORDING_ID = REC_MAIN;

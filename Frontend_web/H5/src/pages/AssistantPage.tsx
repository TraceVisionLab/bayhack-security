import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import {
  Check, ChevronLeft, Clock3, CornerDownLeft, Film, LayoutGrid, LoaderCircle, MapPin, Sparkles, Square,
} from "lucide-react";
import { newId } from "../api/client";
import type { Plan, Query, Run, StationEvent } from "../api/types";
import { BrandMark } from "../components/BrandMark";
import { EvidenceFrame } from "../components/EvidenceFrame";
import { EmptyState, IconButton, Sheet, Spinner, Tag } from "../components/ui";
import { SOURCE_LABEL, errorMessage, eventTypeLabel, offsetLabel, rangeLabel, timeLabel } from "../format";
import { useLoad } from "../hooks";
import AgentPage from "./AgentPage";

const PROMPTS = [
  "这段录像里有哪些人物活动?",
  "这个区域有哪些可核查的事件?",
  "能给我看看相关关键帧吗?",
];

const TOOL_STEPS = ["加载核查流程", "检索区域事件", "匹配相关片段", "读取关键帧资料", "汇总结论与待核查项"];

interface Turn {
  id: string;
  question: string;
  plan: Plan | null;
  planStatus: "pending" | "draft" | "running" | "done" | "failed";
  run: Run | null;
  error: unknown;
  activeStep: number;
}

export default function AssistantPage() {
  return import.meta.env.VITE_TRACE_MODE === "mock" ? <DemoAssistantPage /> : <AgentPage />;
}

function DemoAssistantPage() {
  const navigate = useNavigate();
  const station = useLoad(() => import("../api/mock"), []);
  const [conversationId, setConversationId] = useState(() => newId("conv"));
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [overlay, setOverlay] = useState<"recording" | "zone" | "prompts" | "history" | null>(null);
  const [recordingId, setRecordingId] = useState<string | null>(null);
  const [zoneId, setZoneId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const bottom = useRef<HTMLDivElement | null>(null);
  const timers = useRef<number[]>([]);

  useEffect(() => () => { timers.current.forEach(clearInterval); }, []);
  useEffect(() => { bottom.current?.scrollIntoView({ block: "end", behavior: "smooth" }); }, [turns]);

  const data = station.data;
  const recordings = data?.mockRecordings.filter(item => item.publication_status === "published") ?? [];
  const recording = recordings.find((r) => r.recording_id === recordingId) ?? recordings[0];
  const camera = data?.mockCameras.find(item => item.camera_id === recording?.camera_id);
  const cameraName = (id: string) => data?.mockCameras.find(item => item.camera_id === id)?.name ?? id;
  const zones = camera?.zones ?? [];
  const zone = zones.find((z) => z.zone_id === zoneId) ?? zones[0];
  const scope: Query | null = recording && zone ? {
    recording_id: recording.recording_id, camera_id: recording.camera_id, zone_id: zone.zone_id,
    start_offset_ms: 0, end_offset_ms: recording.duration_ms,
  } : null;
  const running = turns.some((t) => t.planStatus === "running" || t.planStatus === "draft");

  const patchTurn = (id: string, patch: Partial<Turn>) =>
    setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, ...patch } : t)));

  const submit = async (textRaw = question) => {
    const text = textRaw.trim();
    if (!data || !scope || !text || submitting || running) return;
    setSubmitting(true);
    const turnId = newId("msg");
    const optimistic: Turn = {
      id: turnId, question: text, plan: null, planStatus: "pending",
      run: null, error: undefined, activeStep: 0,
    };
    setTurns((prev) => [...prev, optimistic]);
    try {
      data.mockCreateMessage(conversationId, turnId, text);
      await new Promise(resolve => setTimeout(resolve, 650));
      const plan = data.mockCreatePlan(scope);
      patchTurn(turnId, { plan, planStatus: "draft" });
      setQuestion("");
    } catch (error) {
      patchTurn(turnId, { planStatus: "failed", error });
    } finally {
      setSubmitting(false);
    }
  };

  const confirmPlan = async (turn: Turn) => {
    if (!data || !turn.plan) return;
    patchTurn(turn.id, { planStatus: "running", activeStep: 0 });
    // Reveal steps progressively so the in-progress state is legible, then
    // settle on the authoritative run returned by the service.
    let step = 0;
    const timer = window.setInterval(() => {
      step += 1;
      patchTurn(turn.id, { activeStep: Math.min(step, TOOL_STEPS.length - 1) });
      if (step >= TOOL_STEPS.length) clearInterval(timer);
    }, 420);
    timers.current.push(timer);
    try {
      await new Promise(resolve => setTimeout(resolve, 500));
      const run = data.mockStartRun(newId("run"), turn.id, turn.plan);
      patchTurn(turn.id, { run, planStatus: "done", activeStep: TOOL_STEPS.length });
    } catch (error) {
      patchTurn(turn.id, { planStatus: "failed", error });
    }
  };

  const stopCurrent = async (turn: Turn) => {
    if (!turn.run) { patchTurn(turn.id, { planStatus: "failed" }); return; }
    try {
      const run = (await import("../api/mock")).mockStopRun(turn.run.run_id);
      patchTurn(turn.id, { run, planStatus: "done" });
    } catch { /* keep current card */ }
  };

  const newSession = () => {
    setConversationId(newId("conv"));
    setTurns([]);
    setOverlay(null);
  };

  return (
    <div className="page page--trace">
      <div className="ambient" aria-hidden />
      <header className="sub-header sub-header--trace">
        <IconButton label="返回首页" className="glass-btn" onClick={() => navigate("/")}>
          <ChevronLeft size={22} />
        </IconButton>
        <h1>TraceScope Vision <small>AI 追溯</small></h1>
        <IconButton label="历史会话" className="glass-btn" onClick={() => setOverlay("history")}>
          <Clock3 size={19} />
        </IconButton>
      </header>

      <main className="trace__body">
        {turns.length === 0 ? (
          <section className="welcome">
            <span className="welcome__brand" aria-hidden><BrandMark size={76} /></span>
            <h2>Hi，我是 TraceScope 追溯助手</h2>
            <p>让每一次寻找，都不再大海捞针。说一句话，找回那件快递——选择录像与区域，AI 帮你检索人物活动与关键帧证据。</p>
            {station.error ? (
              <p className="inline-error" role="alert">{errorMessage(station.error)}</p>
            ) : !data ? (
              <Spinner label="正在读取录像…" />
            ) : recordings.length === 0 ? (
              <EmptyState title="暂无已发布录像" detail="录像发布后即可发起追溯。" />
            ) : (
              <div className="prompt-list">
                {PROMPTS.map((prompt) => (
                  <button key={prompt} type="button" className="prompt" disabled={!scope || submitting || running}
                    onClick={() => void submit(prompt)}>
                    <Sparkles size={14} aria-hidden />{prompt}
                  </button>
                ))}
              </div>
            )}
          </section>
        ) : (
          turns.map((turn) => (
            <TurnView key={turn.id} turn={turn}
              onConfirm={() => void confirmPlan(turn)}
              onCancel={() => patchTurn(turn.id, { planStatus: "failed", plan: null })}
              onStop={() => void stopCurrent(turn)} />
          ))
        )}
        <div ref={bottom} />
      </main>

      <footer className="composer">
        {data && recordings.length > 0 && (
          <div className="chip-row" aria-label="查询范围">
            <button type="button" className="chip" onClick={() => setOverlay("recording")}>
              <Film size={13} aria-hidden />{recording ? cameraName(recording.camera_id) : "录像"}
            </button>
            <button type="button" className="chip" disabled={!recording} onClick={() => setOverlay("zone")}>
              <MapPin size={13} aria-hidden />{zone?.name ?? zone?.zone_id ?? "区域"}
            </button>
            <button type="button" className="chip" onClick={() => setOverlay("prompts")}>
              <LayoutGrid size={13} aria-hidden />示例问题
            </button>
          </div>
        )}
        <form className="composer__input" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
          <textarea rows={1} value={question} maxLength={2000} placeholder="这段录像里发生了什么?"
            aria-label="问题" onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault(); void submit();
              }
            }} />
          <button type="submit" className="composer__send" aria-label="发送" title="发送"
            disabled={!scope || !question.trim() || submitting || running}>
            {submitting ? <LoaderCircle className="spin" size={19} /> : <CornerDownLeft size={19} />}
          </button>
        </form>
        <p className="composer__note">上述内容由 AI 生成,仅供参考 · 结论需结合关键帧人工核查</p>
      </footer>

      {overlay === "recording" && (
        <Sheet title="选择录像" onClose={() => setOverlay(null)}>
          <div className="option-list">
            {recordings.map((item) => (
              <button key={item.recording_id} type="button"
                className={"option option--stacked" + (item.recording_id === recording?.recording_id ? " is-selected" : "")}
                onClick={() => { setRecordingId(item.recording_id); setZoneId(null); setOverlay(null); }}>
                <span>{cameraName(item.camera_id)} · {offsetLabel(item.duration_ms)}</span>
                <span className="tag-row">
                  {SOURCE_LABEL[item.source_mode] && <Tag tone="blue">{SOURCE_LABEL[item.source_mode]}</Tag>}
                  <span className="muted">入库 {timeLabel(item.created_at)}</span>
                </span>
              </button>
            ))}
          </div>
        </Sheet>
      )}
      {overlay === "zone" && (
        <Sheet title="区域 / 货架" onClose={() => setOverlay(null)}>
          {zones.length === 0 ? <EmptyState title="该镜头尚未配置区域" /> : (
            <div className="option-list">
              {zones.map((z) => (
                <button key={z.zone_id} type="button"
                  className={"option" + (z.zone_id === zone?.zone_id ? " is-selected" : "")}
                  onClick={() => { setZoneId(z.zone_id); setOverlay(null); }}>
                  {z.name ?? z.zone_id}
                </button>
              ))}
            </div>
          )}
        </Sheet>
      )}
      {overlay === "prompts" && (
        <Sheet title="示例问题" onClose={() => setOverlay(null)}>
          <div className="option-list">
            {PROMPTS.map((prompt) => (
              <button key={prompt} type="button" className="option"
                onClick={() => { setQuestion(prompt); setOverlay(null); }}>{prompt}</button>
            ))}
          </div>
        </Sheet>
      )}
      {overlay === "history" && <HistorySheet onClose={() => setOverlay(null)} onNew={newSession} />}
    </div>
  );
}

function TurnView(props: {
  turn: Turn; onConfirm: () => void; onCancel: () => void; onStop: () => void;
}) {
  const { turn } = props;
  return (
    <div className="turn">
      <p className="bubble bubble--user">{turn.question}</p>
      {turn.planStatus === "pending" && (
        <div className="bubble bubble--assistant"><LoaderCircle className="spin" size={15} aria-hidden />正在生成分析计划…</div>
      )}
      {turn.plan && turn.planStatus === "draft" && (
        <div className="bubble bubble--assistant plan-card">
          <strong>分析计划</strong>
          <p>{turn.plan.query_text}</p>
          <ol>
            {turn.plan.steps.map((step, i) => <li key={i}>{step}</li>)}
          </ol>
          <div className="plan-card__actions">
            <button type="button" className="btn btn--primary" onClick={props.onConfirm}>确认并开始分析</button>
            <button type="button" className="btn btn--ghost" onClick={props.onCancel}>取消</button>
          </div>
        </div>
      )}
      {turn.planStatus === "running" && (
        <div className="bubble bubble--assistant run-live">
          <div className="run-live__head">
            <strong>正在核查</strong>
            <button type="button" className="text-button" onClick={props.onStop}>
              <Square size={12} aria-hidden /> 停止
            </button>
          </div>
          <ol className="run-steps">
            {TOOL_STEPS.map((label, i) => (
              <li key={label} className={i < turn.activeStep ? "is-done" : i === turn.activeStep ? "is-active" : ""}>
                {i < turn.activeStep ? <Check size={13} aria-hidden /> : i === turn.activeStep ? <LoaderCircle className="spin" size={13} /> : <span className="run-steps__dot" />}
                {label}
              </li>
            ))}
          </ol>
        </div>
      )}
      {turn.run && <RunResult run={turn.run} />}
      {turn.planStatus === "failed" && turn.error !== undefined && (
        <p className="inline-error" role="alert">{errorMessage(turn.error)}</p>
      )}
      {turn.planStatus === "failed" && !turn.run && turn.error === undefined && (
        <p className="bubble bubble--assistant muted">已取消本次分析计划。</p>
      )}
    </div>
  );
}

function RunResult({ run }: { run: Run }) {
  const navigate = useNavigate();
  const [frames, setFrames] = useState<Record<string, StationEvent>>({});
  const eventCards = useMemo(
    () => (run.cards?.cards ?? []).filter((c) => c.kind === "event_evidence"),
    [run],
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const loaded: Record<string, StationEvent> = {};
      for (const card of eventCards) {
        if (card.kind !== "event_evidence") continue;
        try {
          const bundle = (await import("../api/mock")).mockGetEvent(card.event_id);
          loaded[card.event_id] = bundle.event;
        } catch { /* card still renders from payload */ }
      }
      if (!cancelled && Object.keys(loaded).length) setFrames(loaded);
    })();
    return () => { cancelled = true; };
  }, [eventCards]);

  return (
    <div className="bubble bubble--assistant run-result">
      <strong className="run-result__status">核查完成</strong>
      {run.summary && <p className="run-card__text">{run.summary}</p>}
      <div className="run-result__cards">
        {eventCards.map((card) => {
          if (card.kind !== "event_evidence") return null;
          const event = frames[card.event_id];
          return (
            <button key={card.event_id} type="button" className="result-card"
              onClick={() => navigate(`/events/${encodeURIComponent(card.event_id)}?recording=${encodeURIComponent(run.plan.query.recording_id)}`)}>
              <span className="result-card__head">
                <strong>{eventTypeLabel(card.event_type)}</strong>
                <span className="mono muted">{rangeLabel(card.start_offset_ms, card.end_offset_ms)}</span>
              </span>
              {event?.summary && <span className="result-card__summary">{event.summary}</span>}
              <span className="result-card__frames">
                {card.evidence.slice(0, 3).map((item) => (
                  <EvidenceFrame key={item.evidence_id} evidence={{
                    evidence_id: item.evidence_id, event_id: item.event_id,
                    offset_ms: item.offset_ms, media_status: item.media_status,
                    media_url: null, label: event?.summary ?? null,
                  }} className="result-card__frame" />
                ))}
              </span>
              <span className="tag-row">
                <Tag tone={card.observation_status === "candidate" ? "amber" : "green"}>
                  {card.observation_status === "candidate" ? "待人工核查" : "画面观测记录"}
                </Tag>
                <span className="muted">{card.evidence.length} 张关键帧 · 点击查看事件</span>
              </span>
            </button>
          );
        })}
        {(run.cards?.cards ?? []).filter((c) => c.kind === "coverage_gap").map((card, i) => (
          card.kind === "coverage_gap" && (
            <div key={i} className="result-card result-card--gap">
              <strong>{card.title}</strong>
              <p>{card.detail}</p>
            </div>
          )
        ))}
      </div>
      <p className="sheet-note">引用证据 {run.references.length} 项 · 分析于 {timeLabel(run.finished_at ?? run.created_at)}</p>
    </div>
  );
}

function HistorySheet({ onClose, onNew }: { onClose: () => void; onNew: () => void }) {
  const history = useLoad(async () => (await import("../api/mock")).mockListConversations(), []);
  const items = history.data?.items ?? [];
  return (
    <Sheet title="历史会话" onClose={onClose}
      footer={<button type="button" className="btn btn--primary btn--block" onClick={onNew}>新建会话</button>}>
      {history.error ? (
        <p className="inline-error" role="alert">{errorMessage(history.error)}</p>
      ) : !history.data ? (
        <Spinner label="正在读取历史会话…" />
      ) : items.length === 0 ? (
        <EmptyState title="暂无历史会话" />
      ) : (
        <div className="option-list">
          {items.map((conv) => (
            <div key={conv.conversation_id} className="option option--stacked">
              <span className="mono">{conv.conversation_id}</span>
              <span className="muted">{timeLabel(conv.created_at)}</span>
            </div>
          ))}
        </div>
      )}
    </Sheet>
  );
}

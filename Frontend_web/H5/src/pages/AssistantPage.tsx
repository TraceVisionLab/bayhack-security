import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { useNavigate } from "react-router";
import {
  ArrowUpRight, Check, ChevronLeft, CircleSlash, CircleX, Clock3, CornerDownLeft, Film, LayoutGrid,
  LoaderCircle, MapPin, RefreshCw, Sparkles, Square, Timer,
} from "lucide-react";
import {
  createConversation, createMessage, createPlan, getEvent, getRun, listConversations,
  newId, startRun, stopRun,
} from "../api/client";
import { ApiError } from "../api/errors";
import type {
  CoverageGapCard, EventEvidenceCard, Plan, Query, Run, RunStatusCard, RunSummaryCard, StationEvent, ToolCall, ToolName,
} from "../api/types";
import { BrandMark } from "../components/BrandMark";
import { EvidenceFrame } from "../components/EvidenceFrame";
import { EmptyState, IconButton, Sheet, Skeleton, Tag } from "../components/ui";
import { SOURCE_LABEL, errorMessage, eventTypeLabel, isAbort, offsetLabel, rangeLabel, timeLabel } from "../format";
import { useLoad } from "../hooks";
import { cameraName } from "../station";
import { mockCameras, mockRecordings } from "../api/mock";
import AgentPage from "./AgentPage";

const PROMPTS = [
  "这段录像里有哪些人物活动?",
  "这个区域有哪些可核查的事件?",
  "能给我看看相关关键帧吗?",
];

// Labels for real tool calls; TOOL_STEPS is the fallback when a run carries no `progress`.
const TOOL_LABEL: Record<ToolName, string> = {
  load_skill: "加载核查流程",
  search_events: "检索区域事件",
  semantic_search_events: "语义检索事件",
  get_event: "读取事件详情",
  get_evidence: "读取关键帧资料",
  read_recording: "读取录像信息",
};
const TOOL_STEPS = ["加载核查流程", "检索区域事件", "匹配相关片段", "读取关键帧资料", "汇总结论与待核查项"];
const POLL_MS = 400;

interface Turn {
  id: string;
  question: string;
  plan: Plan | null;
  planStatus: "pending" | "draft" | "running" | "done" | "failed";
  run: Run | null;
  error: unknown;
  activeStep: number;
  startedAt: number | null;
  stopping: boolean;
}

function failureText(error: unknown): string {
  if (error instanceof ApiError) return errorMessage(error);
  if (error && typeof error === "object" && typeof (error as { message?: unknown }).message === "string") {
    return (error as { message: string }).message;
  }
  return errorMessage(error);
}

function delay(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const onAbort = () => { window.clearTimeout(id); reject(new DOMException("Aborted", "AbortError")); };
    const id = window.setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    if (signal?.aborted) onAbort();
    else signal?.addEventListener("abort", onAbort, { once: true });
  });
}

function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false);
  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReduced(media.matches);
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);
  return reduced;
}

function useTypewriter(text: string, speedMs = 14, animate = true) {
  const reduced = usePrefersReducedMotion();
  const active = animate && !reduced;
  const [count, setCount] = useState(() => (active ? 0 : text.length));
  const skipped = useRef(false);
  useEffect(() => {
    skipped.current = false;
    if (!active) {
      setCount(text.length);
      return undefined;
    }
    setCount(0);
    let i = 0;
    const id = window.setInterval(() => {
      if (skipped.current) {
        window.clearInterval(id);
        return;
      }
      i += 1;
      setCount(i);
      if (i >= text.length) window.clearInterval(id);
    }, speedMs);
    return () => window.clearInterval(id);
  }, [text, speedMs, active]);
  return {
    shown: active ? text.slice(0, count) : text,
    done: !active || count >= text.length,
    skip: () => { skipped.current = true; setCount(text.length); },
  };
}

function useCountUp(target: number, durationMs = 600, animate = true): number {
  const reduced = usePrefersReducedMotion();
  const active = animate && !reduced;
  const [value, setValue] = useState(() => (active ? 0 : target));
  useEffect(() => {
    if (!active) {
      setValue(target);
      return undefined;
    }
    let frame = 0;
    const start = performance.now();
    setValue(0);
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / durationMs);
      setValue(Math.round(target * (1 - Math.pow(1 - progress, 3))));
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, durationMs, active]);
  return active ? value : target;
}

export default function AssistantPage() {
  return import.meta.env.VITE_TRACE_MODE === "mock" ? <DemoAssistantPage /> : <AgentPage />;
}

function DemoAssistantPage() {
  const navigate = useNavigate();
  const [conversationId, setConversationId] = useState(() => newId("conv"));
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [overlay, setOverlay] = useState<"recording" | "zone" | "prompts" | "history" | null>(null);
  const [recordingId, setRecordingId] = useState<string | null>(null);
  const [zoneId, setZoneId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const bottom = useRef<HTMLDivElement | null>(null);
  const aborts = useRef(new Map<string, AbortController>());
  const stopRequests = useRef(new Set<string>());

  useEffect(() => {
    const controllers = aborts.current;
    return () => {
      controllers.forEach((controller) => controller.abort());
      controllers.clear();
    };
  }, []);

  const turnCount = turns.length;
  const lastStatus = turns[turns.length - 1]?.planStatus ?? null;
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [turnCount, lastStatus]);

  const station = { error: null as unknown };
  const data = useMemo(() => {
    const recordings = mockRecordings.filter((r) => r.publication_status === "published");
    const recordingsByCamera = new Map<string, typeof recordings>();
    for (const rec of recordings) {
      recordingsByCamera.set(rec.camera_id, [...(recordingsByCamera.get(rec.camera_id) ?? []), rec]);
    }
    return { groups: [] as unknown[], cameras: mockCameras, recordings, recordingsByCamera };
  }, []);
  const recordings = data?.recordings ?? [];
  const recording = recordings.find((r) => r.recording_id === recordingId) ?? recordings[0];
  const camera = recording ? data?.cameras.find((c) => c.camera_id === recording.camera_id) : undefined;
  const zones = camera?.zones ?? [];
  const zone = zones.find((z) => z.zone_id === zoneId) ?? zones[0];
  const scope: Query | null = recording && zone ? {
    recording_id: recording.recording_id, camera_id: recording.camera_id, zone_id: zone.zone_id,
    start_offset_ms: 0, end_offset_ms: recording.duration_ms,
  } : null;
  const running = turns.some((t) => t.planStatus === "running" || t.planStatus === "draft");

  const patchTurn = useCallback((id: string, patch: Partial<Turn>) => {
    setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, ...patch } : t)));
  }, []);

  const settleRun = useCallback((turnId: string, run: Run) => {
    if (run.status === "failed") {
      patchTurn(turnId, {
        run, planStatus: "failed", error: run.error ?? new Error("核查未完成"),
        activeStep: TOOL_STEPS.length, stopping: false,
      });
    } else {
      patchTurn(turnId, {
        run, planStatus: "done", activeStep: TOOL_STEPS.length, stopping: false, error: undefined,
      });
    }
  }, [patchTurn]);

  const watchRun = async (turnId: string, runId: string, first: Run) => {
    const controller = new AbortController();
    aborts.current.get(turnId)?.abort();
    aborts.current.set(turnId, controller);
    // Services that do not report `progress` still get a legible step animation.
    const localTimer = window.setInterval(() => {
      setTurns((prev) => prev.map((t) => (t.id === turnId && t.planStatus === "running" && !t.run?.progress?.length
        ? { ...t, activeStep: Math.min(t.activeStep + 1, TOOL_STEPS.length - 1) } : t)));
    }, 700);
    try {
      let run = first;
      while (run.status === "running") {
        await delay(POLL_MS, controller.signal);
        run = await getRun(runId, controller.signal);
        if (controller.signal.aborted) return;
        patchTurn(turnId, { run });
      }
      settleRun(turnId, run);
    } catch (error) {
      if (isAbort(error) || controller.signal.aborted) return;
      patchTurn(turnId, { planStatus: "failed", error, stopping: false });
    } finally {
      window.clearInterval(localTimer);
      if (aborts.current.get(turnId) === controller) aborts.current.delete(turnId);
    }
  };

  const submit = async (textRaw = question) => {
    const text = textRaw.trim();
    if (!scope || !text || submitting || running) return;
    setSubmitting(true);
    const turnId = newId("msg");
    const optimistic: Turn = {
      id: turnId, question: text, plan: null, planStatus: "pending",
      run: null, error: undefined, activeStep: 0, startedAt: null, stopping: false,
    };
    setTurns((prev) => [...prev, optimistic]);
    try {
      await createConversation(conversationId);
      await createMessage(conversationId, turnId, text);
      const plan = await createPlan(turnId, scope);
      patchTurn(turnId, { plan, planStatus: "draft" });
      setQuestion("");
    } catch (error) {
      patchTurn(turnId, { planStatus: "failed", error });
    } finally {
      setSubmitting(false);
    }
  };

  const confirmPlan = async (turn: Turn) => {
    if (!turn.plan) return;
    const runId = newId("run");
    stopRequests.current.delete(turn.id);
    patchTurn(turn.id, {
      planStatus: "running", activeStep: 0, run: null, error: undefined,
      startedAt: Date.now(), stopping: false,
    });
    let run: Run;
    try {
      run = await startRun(runId, turn.id, turn.plan);
    } catch (error) {
      patchTurn(turn.id, { planStatus: "failed", error });
      return;
    }
    if (stopRequests.current.has(turn.id)) {
      // Stop was pressed while the run was still starting up.
      stopRequests.current.delete(turn.id);
      try {
        run = await stopRun(runId);
      } catch { /* stop call failed: keep watching the run below */ }
      patchTurn(turn.id, { run, stopping: false });
    } else {
      patchTurn(turn.id, { run });
    }
    if (run.status === "running") await watchRun(turn.id, runId, run);
    else settleRun(turn.id, run);
  };

  const stopCurrent = (turn: Turn) => {
    if (turn.stopping) return;
    stopRequests.current.add(turn.id);
    patchTurn(turn.id, { stopping: true });
    const runId = turn.run?.run_id;
    if (!runId) return; // startRun still in flight; confirmPlan completes the stop
    aborts.current.get(turn.id)?.abort();
    void (async () => {
      try {
        const run = await stopRun(runId);
        stopRequests.current.delete(turn.id);
        settleRun(turn.id, run);
      } catch (error) {
        stopRequests.current.delete(turn.id);
        patchTurn(turn.id, { planStatus: "failed", error, stopping: false });
      }
    })();
  };

  const newSession = () => {
    aborts.current.forEach((controller) => controller.abort());
    aborts.current.clear();
    stopRequests.current.clear();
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
              <div className="welcome__loading" role="status">
                <span className="sr-only">正在读取录像…</span>
                <Skeleton width={196} height={18} radius={9} />
                {PROMPTS.map((prompt) => <Skeleton key={prompt} width="100%" height={46} radius={14} />)}
              </div>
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
              onStop={() => stopCurrent(turn)} />
          ))
        )}
        <div ref={bottom} />
      </main>

      <footer className="composer">
        {data && recordings.length > 0 && (
          <div className="chip-row" aria-label="查询范围">
            <button type="button" className="chip" onClick={() => setOverlay("recording")}>
              <Film size={13} aria-hidden />{recording ? cameraName(data.cameras, recording.camera_id) : "录像"}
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
                <span>{cameraName(data.cameras, item.camera_id)} · {offsetLabel(item.duration_ms)}</span>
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
  const cancelled = turn.planStatus === "failed" && !turn.run && turn.error === undefined;
  return (
    <div className="turn">
      <p className="bubble bubble--user">{turn.question}</p>
      {turn.planStatus === "pending" && (
        <div className="bubble bubble--assistant plan-pending" role="status">
          <Skeleton lines={3} height={11} />
          <p className="plan-pending__note">
            <LoaderCircle className="spin" size={13} aria-hidden /> 正在生成分析计划…
          </p>
        </div>
      )}
      {turn.plan && turn.planStatus === "draft" && (
        <div className="bubble bubble--assistant plan-card">
          <strong>分析计划</strong>
          <p className="plan-card__text">{turn.plan.query_text}</p>
          <ol>
            {turn.plan.steps.map((step, i) => (
              <li key={i} className="plan-step" style={{ "--stagger": i } as CSSProperties}>{step}</li>
            ))}
          </ol>
          <div className="plan-card__actions">
            <button type="button" className="btn btn--primary" onClick={props.onConfirm}>确认并开始分析</button>
            <button type="button" className="btn btn--ghost" onClick={props.onCancel}>取消</button>
          </div>
        </div>
      )}
      {turn.planStatus === "running" && <RunLive turn={turn} onStop={props.onStop} />}
      {turn.run && turn.run.status !== "running" && <RunResult run={turn.run} />}
      {turn.planStatus === "failed" && turn.error !== undefined && (
        <div className="turn-error">
          <p className="inline-error" role="alert">{failureText(turn.error)}</p>
          {turn.plan && (
            <button type="button" className="btn btn--ghost turn-error__retry" onClick={props.onConfirm}>
              <RefreshCw size={14} aria-hidden /> 重试
            </button>
          )}
        </div>
      )}
      {cancelled && <p className="bubble bubble--assistant muted">已取消本次分析计划。</p>}
    </div>
  );
}

function ToolIcon({ status }: { status: ToolCall["status"] }) {
  if (status === "running") return <LoaderCircle className="spin" size={13} aria-hidden />;
  if (status === "completed") return <Check size={13} aria-hidden />;
  if (status === "failed") return <CircleX size={13} aria-hidden />;
  return <CircleSlash size={13} aria-hidden />;
}

function toolTone(status: ToolCall["status"]): string {
  if (status === "running") return "is-active";
  if (status === "completed") return "is-done";
  if (status === "failed") return "is-failed";
  return "is-muted";
}

function RunLive(props: { turn: Turn; onStop: () => void }) {
  const { turn } = props;
  const progress = turn.run?.progress ?? [];
  const useReal = progress.length > 0;
  const total = useReal ? progress.length : TOOL_STEPS.length;
  const completed = useReal
    ? progress.filter((call) => call.status === "completed").length
    : Math.min(turn.activeStep, total - 1);
  const pct = total ? Math.round((completed / total) * 100) : 0;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(id);
  }, []);
  const elapsed = turn.startedAt ? Math.max(0, now - turn.startedAt) : 0;
  return (
    <div className="bubble bubble--assistant run-live" role="status" aria-live="polite">
      <div className="run-live__head">
        <strong>正在核查</strong>
        <span className="run-live__meta">
          <span className="run-timer mono" aria-label={`已用时 ${offsetLabel(elapsed)}`}>
            <Timer size={12} aria-hidden /> {offsetLabel(elapsed)}
          </span>
          <button type="button" className="text-button" onClick={props.onStop} disabled={turn.stopping}>
            {turn.stopping ? <LoaderCircle className="spin" size={12} aria-hidden /> : <Square size={12} aria-hidden />}
            {turn.stopping ? "正在停止…" : "停止"}
          </button>
        </span>
      </div>
      <div className="run-progress" role="progressbar" aria-valuemin={0} aria-valuemax={total}
        aria-valuenow={completed} aria-label="核查进度">
        <i style={{ width: `${pct}%` }} />
      </div>
      <p className="run-progress__label mono"><span>{completed} / {total} 步</span><span>{pct}%</span></p>
      <ol className="run-steps">
        {useReal
          ? progress.map((call, i) => (
              <li key={call.call_id} className={toolTone(call.status)} style={{ "--stagger": i } as CSSProperties}>
                <ToolIcon status={call.status} />
                {TOOL_LABEL[call.tool] ?? call.tool}
              </li>
            ))
          : TOOL_STEPS.map((label, i) => {
              const tone = i < turn.activeStep ? "is-done" : i === turn.activeStep ? "is-active" : "";
              return (
                <li key={label} className={tone}>
                  {i < turn.activeStep
                    ? <Check size={13} aria-hidden />
                    : i === turn.activeStep
                      ? <LoaderCircle className="spin" size={13} aria-hidden />
                      : <span className="run-steps__dot" />}
                  {label}
                </li>
              );
            })}
      </ol>
    </div>
  );
}

function FrameSlot({ children }: { children: ReactNode }) {
  const reduced = usePrefersReducedMotion();
  const [ready, setReady] = useState(reduced);
  useEffect(() => {
    if (reduced) {
      setReady(true);
      return undefined;
    }
    const id = window.setTimeout(() => setReady(true), 160);
    return () => window.clearTimeout(id);
  }, [reduced]);
  return <span className={"frame-slot" + (ready ? " is-ready" : "")}>{children}</span>;
}

function Stat({ label, value }: { label: string; value: number }) {
  const shown = useCountUp(value, 600, true);
  return (
    <span className="result-stat">
      <strong>{shown}</strong>
      <small>{label}</small>
    </span>
  );
}

function RunResult({ run }: { run: Run }) {
  const navigate = useNavigate();
  const [events, setEvents] = useState<Record<string, StationEvent>>({});
  const [settled, setSettled] = useState<Record<string, boolean>>({});
  const summaryCard = useMemo(
    () => (run.cards?.cards ?? []).find((c): c is RunSummaryCard => c.kind === "run_summary"),
    [run.cards],
  );
  const eventCards = useMemo(
    () => (run.cards?.cards ?? []).filter((c): c is EventEvidenceCard => c.kind === "event_evidence"),
    [run.cards],
  );
  const gapCards = useMemo(
    () => (run.cards?.cards ?? []).filter((c): c is CoverageGapCard => c.kind === "coverage_gap"),
    [run.cards],
  );
  const statusCards = useMemo(
    () => (run.cards?.cards ?? []).filter((c): c is RunStatusCard => c.kind === "run_status"),
    [run.cards],
  );

  useEffect(() => {
    let cancelled = false;
    for (const card of eventCards) {
      getEvent(card.event_id)
        .then((bundle) => {
          if (!cancelled) setEvents((prev) => ({ ...prev, [card.event_id]: bundle.event }));
        })
        .catch(() => { /* the card still renders from the run payload */ })
        .finally(() => {
          if (!cancelled) setSettled((prev) => ({ ...prev, [card.event_id]: true }));
        });
    }
    return () => { cancelled = true; };
  }, [eventCards]);

  const summary = run.summary ?? "";
  const typed = useTypewriter(summary, 14, Boolean(summary));
  const frameCount = eventCards.reduce((total, card) => total + card.evidence.length, 0);
  const referenceCount = run.references?.length ?? 0;
  const cardsWithOrder = useMemo(() => [
    ...(summaryCard ? [{ kind: "summary" as const, card: summaryCard }] : []),
    ...eventCards.map((card) => ({ kind: "event" as const, card })),
    ...gapCards.map((card) => ({ kind: "gap" as const, card })),
    ...statusCards.map((card) => ({ kind: "status" as const, card })),
  ], [summaryCard, eventCards, gapCards, statusCards]);
  const completed = run.status === "completed";

  return (
    <div className="bubble bubble--assistant run-result" onClick={() => { if (!typed.done) typed.skip(); }}>
      {completed && <strong className="run-result__status">核查完成</strong>}
      {run.status === "failed" && <strong className="run-result__status run-result__status--failed">核查未完成</strong>}
      {summary && (
        <p className="run-card__text" title={typed.done ? undefined : "点击跳过"}>
          {typed.shown}
          {!typed.done && <span className="type-caret" aria-hidden />}
        </p>
      )}
      {completed && (
        <div className="result-stats" aria-label="核查统计">
          <Stat label="事件数" value={eventCards.length} />
          <Stat label="关键帧数" value={frameCount} />
          <Stat label="引用证据数" value={referenceCount} />
        </div>
      )}
      {cardsWithOrder.length > 0 && (
        <div className="run-result__cards">
          {cardsWithOrder.map((entry, i) => {
            const style = { "--stagger": i } as CSSProperties;
            if (entry.kind === "summary") {
              return (
                <div key="run_summary" className="result-card result-card--summary" style={style}>
                  <strong>{entry.card.title}</strong>
                  <p>{entry.card.summary}</p>
                </div>
              );
            }
            if (entry.kind === "gap") {
              return (
                <div key={`gap_${i}`} className="result-card result-card--gap" style={style}>
                  <strong>{entry.card.title}</strong>
                  <p>{entry.card.detail}</p>
                </div>
              );
            }
            if (entry.kind === "status") {
              return (
                <div key={`status_${i}`}
                  className={`result-card result-card--status result-card--${entry.card.status}`} style={style}>
                  <strong>{entry.card.title}</strong>
                  <p>{entry.card.detail}</p>
                </div>
              );
            }
            const card = entry.card;
            const event = events[card.event_id];
            const done = settled[card.event_id];
            return (
              <button key={card.event_id} type="button" className="result-card" style={style}
                onClick={() => navigate(`/events/${encodeURIComponent(card.event_id)}?recording=${encodeURIComponent(run.plan.query.recording_id)}`)}>
                <span className="result-card__head">
                  <strong>{eventTypeLabel(card.event_type)}</strong>
                  <span className="result-card__meta">
                    <span className="mono muted">{rangeLabel(card.start_offset_ms, card.end_offset_ms)}</span>
                    <ArrowUpRight size={15} aria-hidden className="result-card__arrow" />
                  </span>
                </span>
                {done ? (
                  event?.summary && <span className="result-card__summary">{event.summary}</span>
                ) : (
                  <Skeleton lines={2} height={11} className="result-card__skeleton" />
                )}
                <span className="result-card__frames">
                  {card.evidence.slice(0, 3).map((item) => (
                    <FrameSlot key={item.evidence_id}>
                      <EvidenceFrame evidence={{
                        evidence_id: item.evidence_id, event_id: item.event_id,
                        offset_ms: item.offset_ms, media_status: item.media_status,
                        media_url: null, label: event?.summary ?? null,
                      }} className="result-card__frame" />
                    </FrameSlot>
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
        </div>
      )}
      {(completed || referenceCount > 0) && (
        <p className="sheet-note result-foot" style={{ "--cards": cardsWithOrder.length } as CSSProperties}>
          引用证据 {referenceCount} 项 · 分析于 {timeLabel(run.finished_at ?? run.created_at)}
        </p>
      )}
    </div>
  );
}

function HistorySheet({ onClose, onNew }: { onClose: () => void; onNew: () => void }) {
  const history = useLoad((signal) => listConversations(signal), []);
  const items = history.data?.items ?? [];
  return (
    <Sheet title="历史会话" onClose={onClose}
      footer={<button type="button" className="btn btn--primary btn--block" onClick={onNew}>新建会话</button>}>
      {history.error ? (
        <p className="inline-error" role="alert">{errorMessage(history.error)}</p>
      ) : !history.data ? (
        <div className="option-list" role="status" aria-label="正在读取历史会话">
          {[0, 1, 2].map((i) => <Skeleton key={i} height={54} radius={13} />)}
        </div>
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

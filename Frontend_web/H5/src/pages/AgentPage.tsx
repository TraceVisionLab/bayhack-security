import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { ChevronLeft, Clock3, CornerDownLeft, LayoutGrid, LoaderCircle, Sparkles, Square } from "lucide-react";
import { createAgentSession, readAgentHistory } from "../api/agentClient";
import { getServiceConfig } from "../api/client";
import { ApiError } from "../api/errors";
import { streamAgentChat } from "../api/agentStream";
import type { AgentCitation, AgentScope, AgentTrace } from "../api/agentTypes";
import { BrandMark } from "../components/BrandMark";
import { AgentEvidence } from "../components/AgentEvidence";
import { HistorySheet, ScopePicker } from "../components/AgentSheets";
import { LostTraceStrip } from "../components/LostTrace";
import { ErrorState, IconButton, Sheet, Spinner } from "../components/ui";
import { errorMessage } from "../format";

const prompts = [
  "快递单号 000a10c9f1c123 丢了，帮我找找接触过它的人",
  "包裹 000a10c9f1c123 找不到，帮我追溯谁接触过",
  "000a10c9f1c123 丢件了，看看时间窗内有哪些人交互过",
];

interface Question {
  message: string;
  scope?: AgentScope;
}

interface ChatEntry {
  role: "assistant" | "user";
  content: string;
  citations: AgentCitation[];
  attachments: AgentTrace[];
  status?: "running" | "done" | "stopped" | "failed";
  citationCount?: number;
  error?: unknown;
  question?: Question;
}

const sessionKey = () => "bayhack.trace.session:" + getServiceConfig().baseUrl;

function lastSession() {
  try {
    const id = Number(sessionStorage.getItem(sessionKey()));
    return Number.isSafeInteger(id) && id > 0 ? id : null;
  } catch { return null; }
}

function rememberSession(id: number | null) {
  try {
    if (id === null) sessionStorage.removeItem(sessionKey());
    else sessionStorage.setItem(sessionKey(), String(id));
  } catch { /* Session storage can be disabled. */ }
}

export default function AgentPage() {
  const [selection, setSelection] = useState(() => ({ id: lastSession(), version: 0 }));
  function select(id: number | null) {
    rememberSession(id);
    setSelection(previous => ({ id, version: previous.version + 1 }));
  }
  return <Conversation key={selection.version} initialId={selection.id} onSelect={select} />;
}

function Conversation({ initialId, onSelect }: { initialId: number | null; onSelect: (id: number | null) => void }) {
  const navigate = useNavigate();
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [draft, setDraft] = useState("");
  const [scope, setScope] = useState<AgentScope>({});
  const [showPrompts, setShowPrompts] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [loading, setLoading] = useState(initialId !== null);
  const [historyError, setHistoryError] = useState<unknown>();
  const session = useRef(initialId);
  const active = useRef<AbortController | null>(null);
  const body = useRef<HTMLElement>(null);
  const follow = useRef(true);
  const running = entries.at(-1)?.status === "running";
  const blocked = running || loading || !!historyError;

  useEffect(() => {
    const controller = new AbortController();
    if (initialId !== null) {
      readAgentHistory(initialId, controller.signal).then(messages => {
        if (controller.signal.aborted) return;
        setEntries(messages.map(message => ({
          ...message,
          citations: message.citations ?? [],
          attachments: message.attachments ?? [],
          citationCount: message.role === "assistant" ? message.citations.length : undefined,
        })));
        setLoading(false);
      }, error => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 404) rememberSession(null);
        setHistoryError(error);
        setLoading(false);
      });
    }
    return () => {
      controller.abort();
      active.current?.abort();
      active.current = null;
    };
  }, [initialId]);
  // Event details and images can change the height after a message has arrived.
  useLayoutEffect(() => {
    const view = body.current;
    if (!view || !entries.length) return;
    const scrollToLatest = () => {
      if (follow.current) view.scrollTop = view.scrollHeight;
    };
    scrollToLatest();
    const resize = new ResizeObserver(scrollToLatest);
    for (const turn of view.children) resize.observe(turn);
    return () => resize.disconnect();
  }, [entries.length]);

  async function send(question: Question) {
    const message = question.message.trim();
    if (!message || active.current || blocked) return;
    const request = new AbortController();
    active.current = request;
    follow.current = true;
    const answer: ChatEntry = { role: "assistant", content: "", citations: [], attachments: [], status: "running", question };
    setEntries(previous => [...previous, { role: "user", content: message, citations: [], attachments: [] }, answer]);
    const update = (patch: Partial<ChatEntry>) => {
      if (active.current !== request) return;
      setEntries(previous => [...previous.slice(0, -1), { ...previous[previous.length - 1], ...patch }]);
    };
    try {
      if (session.current === null) {
        const created = await createAgentSession(request.signal);
        request.signal.throwIfAborted();
        session.current = created.id;
        rememberSession(created.id);
      }
      let content = "";
      let citations: AgentCitation[] = [];
      let attachments: AgentTrace[] = [];
      const done = await streamAgentChat({ sessionId: session.current, message, scope: question.scope }, event => {
        if (event.type === "delta") {
          content += event.text;
          update({ content });
        } else if (event.type === "citation") {
          citations = [...citations, event.citation];
          update({ citations });
        } else if (event.type === "trace") {
          attachments = [...attachments, event.trace];
          update({ attachments });
        }
      }, request.signal);
      update({ status: "done", citationCount: done.citation_count });
    } catch (error) {
      update(request.signal.aborted ? { status: "stopped" } : { status: "failed", error });
    } finally {
      if (active.current === request) active.current = null;
    }
  }

  function submit(message = draft) {
    if (blocked || active.current || !message.trim()) return;
    setDraft("");
    void send({ message, scope: Object.keys(scope).length ? scope : undefined });
  }

  return (
    <div className="page page--trace">
      <div className="ambient" aria-hidden />
      <header className="sub-header sub-header--trace">
        <IconButton label="返回首页" className="glass-btn" onClick={() => navigate("/")}>
          <ChevronLeft size={22} />
        </IconButton>
        <h1>TraceScope Vision <small>AI 追溯</small></h1>
        <IconButton label="历史会话" className="glass-btn" onClick={() => setShowHistory(true)}>
          <Clock3 size={19} />
        </IconButton>
      </header>

      <main className="trace__body" ref={body} onScroll={event => {
        const view = event.currentTarget;
        follow.current = view.scrollHeight - view.scrollTop - view.clientHeight < 48;
      }}>
        {loading ? <Spinner label="正在恢复会话…" /> : historyError ? (
          <div>
            <ErrorState title="会话读取失败" error={historyError} onRetry={() => onSelect(initialId)} />
            <button className="btn btn--primary btn--block" onClick={() => onSelect(null)}>新建会话</button>
          </div>
        ) : entries.length === 0 && (
          <section className="welcome">
            <span className="welcome__brand" aria-hidden><BrandMark size={76} /></span>
            <h2>Hi，我是 TraceScope 追溯助手</h2>
            <p>让每一次寻找，都不再大海捞针。说一句话，找回那件快递——AI 帮你检索人物活动与关键帧证据。</p>
            <div className="prompt-list">
              {prompts.map(prompt => (
                <button key={prompt} type="button" className="prompt" onClick={() => submit(prompt)}>
                  <Sparkles size={14} aria-hidden />{prompt}
                </button>
              ))}
            </div>
          </section>
        )}
        {entries.map((entry, index) => (
          <div key={index} className="turn">
            {entry.role === "user" ? (
              <p className="bubble bubble--user trace-text">{entry.content}</p>
            ) : (
              <div className="bubble bubble--assistant run-result">
                {entry.status === "running" && (
                  <div className="run-live__head">
                    <strong><LoaderCircle className="spin" size={14} /> 正在核查</strong>
                    <button type="button" className="text-button" onClick={() => active.current?.abort()}>
                      <Square size={12} aria-hidden /> 停止
                    </button>
                  </div>
                )}
                {entry.status === "done" && entry.attachments.length === 0 && !entry.content.startsWith("抱歉，我只能处理快递丢失追溯") && <strong className="run-result__status">核查完成</strong>}
                {entry.status === "stopped" && <strong className="muted">已停止</strong>}
                {entry.content && entry.attachments.length === 0 && <p className="run-card__text trace-text">{entry.content}</p>}
                {entry.attachments.map((trace, position) => (
                  <LostTraceStrip key={trace.parcel_no + ":" + position} trace={trace} />
                ))}
                {entry.citations.length > 0 && <AgentEvidence citations={entry.citations} />}
                {entry.citationCount !== undefined && <p className="sheet-note">引用证据 {entry.citationCount} 项</p>}
                {entry.status === "failed" && entry.question && (
                  <div className="inline-error" role="alert">
                    {errorMessage(entry.error)}
                    <button type="button" className="text-button" disabled={running}
                      onClick={() => entry.question && void send(entry.question)}>重试</button>
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
      </main>

      <footer className="composer">
        <div className="chip-row" aria-label="查询范围">
          <ScopePicker scope={scope} onChange={setScope} />
          <button type="button" className="chip" onClick={() => setShowPrompts(true)}>
            <LayoutGrid size={13} aria-hidden />示例问题
          </button>
        </div>
        <form className="composer__input" onSubmit={event => { event.preventDefault(); submit(); }}>
          <textarea rows={1} value={draft} maxLength={2000} placeholder="输入快递单号，查询包裹丢失追溯"
            aria-label="问题" onChange={event => setDraft(event.target.value)}
            onKeyDown={event => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                submit();
              }
            }} />
          <button type="submit" className="composer__send" aria-label="发送" title="发送"
            disabled={!draft.trim() || blocked}>
            {running ? <LoaderCircle className="spin" size={19} /> : <CornerDownLeft size={19} />}
          </button>
        </form>
        <p className="composer__note">上述内容由 AI 生成,仅供参考 · 结论需结合关键帧人工核查</p>
      </footer>
      {showHistory && <HistorySheet onSelect={onSelect} onClose={() => setShowHistory(false)} />}
      {showPrompts && (
        <Sheet title="示例问题" onClose={() => setShowPrompts(false)}>
          <div className="option-list">
            {prompts.map(prompt => (
              <button key={prompt} type="button" className="option"
                onClick={() => { setDraft(prompt); setShowPrompts(false); }}>{prompt}</button>
            ))}
          </div>
        </Sheet>
      )}
    </div>
  );
}

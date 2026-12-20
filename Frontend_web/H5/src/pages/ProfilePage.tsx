import { useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { ChevronRight, LogOut, MessageSquareText, RefreshCw, Search, UserRound } from "lucide-react";
import {
  getPersonProfile, listPersonProfiles,
  type MonitorEvent, type PersonDetail, type PersonProfile,
} from "../api/monitor";
import { BrandMark } from "../components/BrandMark";
import { EventRow } from "../components/EventRow";
import { PersonCover } from "../components/PersonCover";
import { BottomNav, EmptyState, ErrorState, IconButton, Spinner, Tag } from "../components/ui";
import { actionLabel, timeLabel } from "../format";
import { useLoad } from "../hooks";
import { signOut, useSession } from "../session";

export default function ProfilePage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const session = useSession();
  const [keyword, setKeyword] = useState(() => params.get("person") ?? "");
  const [selected, setSelected] = useState<string | null>(() => params.get("person"));

  const profiles = useLoad((signal) => listPersonProfiles({ limit: 100 }, signal), []);
  const detail = useLoad<PersonDetail>(
    selected ? (signal) => getPersonProfile(selected, signal) : null,
    [selected],
  );

  const filter = (person: PersonProfile) =>
    !keyword.trim() || person.human_id.toLowerCase().includes(keyword.trim().toLowerCase());
  const items = useMemo(
    () => (profiles.data?.items ?? []).filter(filter),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [profiles.data, keyword],
  );
  const openEvent = (event: MonitorEvent) => navigate(`/events/${event.id}`);

  return (
    <div className="page">
      <div className="ambient" aria-hidden />
      <header className="profile-header">
        <BrandMark size={48} />
        <div className="profile-header__text">
          <h1>TraceScope Vision</h1>
          <p>{session ? `已登录 · ${session.phone}` : "未登录 · 本地会话"}</p>
        </div>
        <IconButton label="刷新人物档案" className="glass-btn" onClick={profiles.reload}>
          <RefreshCw size={20} />
        </IconButton>
      </header>

      <main className="page__content">
        <section className="card" aria-label="账号">
          <div className="person-row">
            <span className="person-cover person-cover--empty" aria-hidden><UserRound size={22} /></span>
            <span>
              <strong>{session ? session.phone : "未登录"}</strong>
              <br />
              <small className="muted">本机登录会话,与下方检测到的人物档案无关。</small>
            </span>
          </div>
          <div className="auth-sheet-actions">
            {session ? (
              <button type="button" className="btn btn--ghost" onClick={signOut}>
                <LogOut size={15} aria-hidden /> 退出登录
              </button>
            ) : (
              <>
                <button type="button" className="btn btn--ghost" onClick={() => navigate("/login")}>登录</button>
                <button type="button" className="btn btn--primary" onClick={() => navigate("/register")}>注册</button>
              </>
            )}
          </div>
        </section>

        <div className="quick-links">
          <button type="button" className="quick-link" onClick={() => navigate("/messages")}>
            <MessageSquareText size={18} aria-hidden />
            <span><strong>最新事件消息</strong><small>查看最近动态</small></span>
            <ChevronRight size={16} aria-hidden />
          </button>
        </div>

        <label className="search-box">
          <Search size={17} aria-hidden />
          <input type="search" value={keyword} onChange={(e) => setKeyword(e.target.value)}
            placeholder="搜索人物编号" aria-label="搜索人物档案" />
        </label>

        <h2 className="list-title">人物档案</h2>
        <section className="card">
          {profiles.error ? (
            <ErrorState error={profiles.error} title="人物档案读取失败" onRetry={profiles.reload} />
          ) : !profiles.data ? (
            <Spinner label="正在读取人物档案…" />
          ) : items.length === 0 ? (
            <EmptyState
              title={keyword.trim() ? "没有匹配的人物" : "暂无人物档案"}
              detail={keyword.trim() ? `未找到编号包含“${keyword.trim()}”的人物。` : "边缘设备建档后会显示在这里。"} />
          ) : (
            <ul className="review-list">
              {items.map((person) => (
                <li key={person.id}>
                  <button type="button" className="review-item"
                    aria-expanded={selected === person.human_id}
                    onClick={() => setSelected((prev) => (prev === person.human_id ? null : person.human_id))}>
                    <PersonCover humanId={person.human_id}
                      coverAvailable={person.cover_available} coverUrl={person.cover_url} />
                    <span className="review-item__body">
                      <span className="review-item__head">
                        <strong className="mono">{person.human_id}</strong>
                        <Tag tone="blue">{person.event_count} 次事件</Tag>
                      </span>
                      <span className="muted">
                        最近 {person.latest_action ? actionLabel(person.latest_action) : "—"} · {timeLabel(person.latest_started_at)}
                      </span>
                    </span>
                    <ChevronRight size={17} aria-hidden />
                  </button>
                  {selected === person.human_id && (
                    <div className="person-detail">
                      {detail.loading ? (
                        <Spinner label="正在读取人物详情…" />
                      ) : detail.error ? (
                        <ErrorState error={detail.error} title="人物详情读取失败" onRetry={detail.reload} />
                      ) : detail.data ? (
                        <>
                          <p className="sheet-note">
                            首次出现 {timeLabel(detail.data.first_seen_at)} · 最近事件 {detail.data.recent_events.length} 条（共 {detail.data.event_count} 次）
                          </p>
                          {detail.data.recent_events.length > 0 ? (
                            <ol className="timeline">
                              {detail.data.recent_events.map((event) => (
                                <EventRow key={event.id} event={event} onOpen={openEvent} />
                              ))}
                            </ol>
                          ) : (
                            <p className="sheet-note">暂无关联事件。</p>
                          )}
                        </>
                      ) : null}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
        <p className="page-footnote">人物档案来自边缘建档与事件派生(不含特征向量);封面由后端在可用时提供。</p>
      </main>
      <BottomNav />
    </div>
  );
}

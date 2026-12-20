import { useState } from "react";
import { Link } from "react-router";
import { ChevronRight, MessageSquareText, Settings2 } from "lucide-react";
import { getProfile, profiles, type Profile } from "../api/monitor";
import { BrandMark } from "../components/BrandMark";
import { PersonCover } from "../components/PersonCover";
import { EventRows } from "../components/StationEvents";
import { BottomNav, EmptyState, ErrorState, IconButton, Sheet, Spinner } from "../components/ui";
import { timeLabel } from "../format";
import { useLoad } from "../hooks";
import { signOut, useSession } from "../session";

export default function ProfilePage() {
  const session = useSession();
  const [settings, setSettings] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [page, setPage] = useState<{ cursor?: string; previous: Profile[] }>({ previous: [] });
  const { data, error, loading, reload } = useLoad(async signal => ({ ...await profiles(signal, page.cursor), page }), [page]);
  const pending = loading || (!!data && data.page !== page && !error);
  const people = pending || error ? page.previous : [...page.previous, ...(data?.items ?? [])];
  const cursor = data?.next_cursor;
  return <div className="page">
    <header className="profile-header">
      <BrandMark size={48} />
      <div className="profile-header__text">
        <h1>TraceScope Vision</h1><p>{session?.phone ?? "未登录"}</p>
      </div>
      <IconButton label="本地账户" className="glass-btn" onClick={() => setSettings(true)}><Settings2 size={20} /></IconButton>
    </header>
    <main className="page__content">
      <Link className="card station-row" to="/messages"><MessageSquareText size={18} />
        <strong className="station-row__text">最近事件</strong><ChevronRight size={17} /></Link>
      <h2 className="list-title">人物档案</h2>
      <section className="card station-list">
        {people.map(person => <button className="station-row" key={person.id} onClick={() => setSelected(person.human_id)}>
          <PersonCover person={person} />
          <span className="station-row__text">
            <strong>{person.human_id}</strong>
            <small>首次出现 · {timeLabel(person.first_seen_at)}</small>
          </span>
          <small>{person.event_count} 条事件</small><ChevronRight size={16} />
        </button>)}
        {pending ? <Spinner /> : error ? <ErrorState error={error} onRetry={reload} /> : !people.length
          ? <EmptyState title="暂无人物档案" /> : cursor &&
          <button className="btn btn--ghost btn--block" onClick={() => setPage({ cursor, previous: people })}>加载更多</button>}
      </section>
    </main>
    <BottomNav />
    {selected && <ProfileDetail key={selected} id={selected} close={() => setSelected(null)} />}
    {settings && <Sheet title="本地账户" onClose={() => setSettings(false)}>
      {session ? <>
        <p>{session.phone}</p>
        <button className="btn btn--ghost btn--block auth-sheet-exit" onClick={signOut}>退出账号</button>
      </> : <div className="auth-sheet-actions">
        <Link className="btn btn--ghost" to="/login">登录</Link>
        <Link className="btn btn--primary" to="/register">注册</Link>
      </div>}
    </Sheet>}
  </div>;
}

function ProfileDetail({ id, close }: { id: string; close: () => void }) {
  const { data, error, reload } = useLoad(signal => getProfile(id, signal), [id]);
  return <Sheet title="人物档案" onClose={close}>
    {error ? <ErrorState error={error} onRetry={reload} /> : !data ? <Spinner /> : <>
      <div className="station-row">
        <PersonCover person={data} />
        <div className="station-row__text"><strong>{data.human_id}</strong><small>共 {data.event_count} 条事件</small></div>
      </div>
      <h3 className="card__title">最近事件</h3>
      {data.recent_events.length ? <EventRows items={data.recent_events} /> : <EmptyState title="暂无关联事件" />}
    </>}
  </Sheet>;
}

import { useSearchParams } from "react-router";
import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { EventFeed } from "../components/StationEvents";
import { BottomNav, IconButton, SubHeader } from "../components/ui";

const filters = [["all","全部"],["door","门口"],["in","进门"],["out","出门"],["shelf","货架"]] as const;

export default function EventsPage() {
  const [params, setParams] = useSearchParams();
  const [version, setVersion] = useState(0);
  const filter = filters.find(([value]) => value === params.get("filter"))?.[0] ?? "all";
  const today = params.get("today") === "1";
  function select(value: string, day: boolean) {
    setParams({ filter: value, ...(day ? { today: "1" } : {}) }, { replace: true });
  }
  return <div className="page">
    <SubHeader title="事件记录" back="/" right={<IconButton label="刷新" onClick={() => setVersion(v => v+1)}><RefreshCw size={18} /></IconButton>} />
    <main className="page__content">
      <div className="segmented station-filters">
        {filters.map(([value, name]) => <button key={value} aria-pressed={filter === value}
          className={"segmented__item" + (filter === value ? " is-active" : "")}
          onClick={() => select(value, today)}>{name}</button>)}
      </div>
      <div className="station-title">
        <h2>{today ? "今日事件" : "全部日期"}</h2>
        <button className="btn btn--ghost" onClick={() => select(filter, !today)}>{today ? "查看全部日期" : "仅看今日"}</button>
      </div>
      <EventFeed key={version} filter={filter} today={today} />
    </main>
    <BottomNav />
  </div>;
}

import { EventFeed } from "../components/StationEvents";
import { BottomNav, SubHeader } from "../components/ui";

export default function MessagesPage() {
  return <div className="page">
    <SubHeader title="最近事件" />
    <main className="page__content"><EventFeed /></main>
    <BottomNav />
  </div>;
}

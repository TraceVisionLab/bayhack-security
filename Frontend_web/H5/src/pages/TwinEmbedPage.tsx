import { useMemo, useState, type SyntheticEvent } from "react";
import { useSearchParams } from "react-router";
import { RefreshCw, TriangleAlert } from "lucide-react";
import { BottomNav, IconButton, Spinner } from "../components/ui";
import { useStation } from "../station";

// The station twin is the static page kept in <repo>/3D_generation. twin3d.plugin.js
// serves it from this app's origin, so it shares the /api proxy and reads the backend itself.
const TWIN_PAGE = `${import.meta.env.BASE_URL}twin3d/index.html`;
// The twin marks its own document. Anything else that ends up in the frame
// (a 404, a host's SPA fallback) is not it.
const TWIN_MARK = 'meta[name="station-twin"]';

export default function TwinEmbedPage() {
  const [params] = useSearchParams();
  const { mode } = useStation();
  const eventId = params.get("event") ?? "";
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<{ key: string; ok: boolean } | null>(null);

  const src = useMemo(() => {
    const query = new URLSearchParams();
    // Mock mode stays off the network, so the twin plays the replay bundled with it.
    if (mode === "mock") query.set("source", "replay");
    // Backend event ids are integers. Mock ids (evt_0001) do not exist there.
    else if (/^\d+$/.test(eventId)) query.set("event", eventId);
    const text = query.toString();
    return text ? `${TWIN_PAGE}?${text}` : TWIN_PAGE;
  }, [mode, eventId]);

  // One frame per address and retry; a result only counts for the frame it came from.
  const frameKey = `${attempt}:${src}`;
  const state = loaded?.key !== frameKey ? "loading" : loaded.ok ? "ready" : "missing";

  const onLoad = (event: SyntheticEvent<HTMLIFrameElement>) => {
    let ok = false;
    try {
      ok = !!event.currentTarget.contentDocument?.querySelector(TWIN_MARK);
    } catch { /* another origin answered: not the twin */ }
    setLoaded({ key: frameKey, ok });
  };

  return (
    <div className="page page--twin3d">
      <header className="tab-header">
        <h1>数字孪生</h1>
        <IconButton label="重新加载" className="glass-btn" onClick={() => setAttempt((n) => n + 1)}>
          <RefreshCw size={19} />
        </IconButton>
      </header>
      <main className="twin3d">
        {state !== "missing" && (
          <iframe key={frameKey} className="twin3d__frame" title="驿站数字孪生" src={src} onLoad={onLoad} />
        )}
        {state === "loading" && (
          <div className="twin3d__cover"><Spinner label="正在加载孪生场景…" /></div>
        )}
        {state === "missing" && (
          <div className="twin3d__cover">
            <div className="state-block" role="alert">
              <TriangleAlert size={30} className="state-block__icon state-block__icon--red" aria-hidden />
              <p className="state-block__title">孪生页面没有加载出来</p>
              <p className="state-block__detail">页面文件在仓库的 3D_generation 目录，随 H5 托管在 /twin3d/。</p>
              <button type="button" className="btn btn--ghost" onClick={() => setAttempt((n) => n + 1)}>重试</button>
            </div>
          </div>
        )}
      </main>
      <BottomNav />
    </div>
  );
}

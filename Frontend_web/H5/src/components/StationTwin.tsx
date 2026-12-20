import { useEffect, useMemo, useRef, useState, type SyntheticEvent } from "react";
import { TriangleAlert } from "lucide-react";
import { Spinner } from "./ui";

// The station twin is the static page kept in <repo>/3D_generation. twin3d.plugin.js
// serves it from this app's origin, so it shares the /api proxy and reads the backend itself.
const TWIN_PAGE = `${import.meta.env.BASE_URL}twin3d/index.html`;
// The twin marks its own document. Anything else that ends up in the frame
// (a 404, a host's SPA fallback) is not it.
const TWIN_MARK = 'meta[name="station-twin"]';

export interface TwinSeek {
  /** Offset inside the recording, ms. */
  ms: number;
  /** Recording start clock, used by the twin to map onto its absolute timeline. */
  startedAt: string | null;
}

/**
 * The station twin embedded as a card stage. The twin's own timeline is hidden in
 * `embed=card` mode; the host page drives time with `twin:seek` / `twin:play`.
 */
export function StationTwin(props: {
  eventId?: string | null;
  seek: TwinSeek | null;
  playing: boolean;
  className?: string;
}) {
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<{ key: string; error?: string } | null>(null);
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const readyRef = useRef(false);
  const seekRef = useRef(props.seek);
  const playingRef = useRef(props.playing);
  seekRef.current = props.seek;
  playingRef.current = props.playing;

  const src = useMemo(() => {
    const query = new URLSearchParams({ embed: "card", source: "api" });
    if (props.eventId && /^\d+$/.test(props.eventId)) query.set("event", props.eventId);
    return `${TWIN_PAGE}?${query.toString()}`;
  }, [props.eventId]);

  // One frame per address and retry; a result only counts for the frame it came from.
  const frameKey = `${attempt}:${src}`;
  const state = loaded?.key !== frameKey ? "loading" : loaded.error ? "missing" : "ready";

  const post = (message: Record<string, unknown>) => {
    frameRef.current?.contentWindow?.postMessage(message, window.location.origin);
  };

  useEffect(() => {
    readyRef.current = false;
  }, [frameKey]);

  useEffect(() => {
    const timeout = window.setTimeout(() => {
      if (!readyRef.current) setLoaded({ key: frameKey, error: "场景初始化超时，请检查网络和浏览器支持。" });
    }, 30000);
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== location.origin || event.source !== frameRef.current?.contentWindow) return;
      const msg = event.data as { type?: string; reason?: string } | null;
      if (msg?.type === "twin:error") {
        window.clearTimeout(timeout);
        setLoaded({ key: frameKey, error: msg.reason === "webgl" ? "当前浏览器无法启用 WebGL 2。" : "场景数据读取失败，请检查后端连接。" });
        return;
      }
      if (msg?.type !== "twin:ready") return;
      // Messages sent before the twin is ready are lost, so replay the latest state.
      window.clearTimeout(timeout);
      setLoaded(current => current?.key === frameKey && current.error ? current : { key: frameKey });
      readyRef.current = true;
      if (seekRef.current) post({ type: "twin:seek", ...seekRef.current });
      post({ type: "twin:play", on: playingRef.current });
    };
    window.addEventListener("message", onMessage);
    return () => {
      window.clearTimeout(timeout);
      window.removeEventListener("message", onMessage);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [frameKey]);

  useEffect(() => {
    if (!readyRef.current || !props.seek) return;
    post({ type: "twin:seek", ...props.seek });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.seek]);

  useEffect(() => {
    if (!readyRef.current) return;
    post({ type: "twin:play", on: props.playing });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.playing]);

  const onLoad = (event: SyntheticEvent<HTMLIFrameElement>) => {
    let ok = false;
    try {
      ok = !!event.currentTarget.contentDocument?.querySelector(TWIN_MARK);
    } catch { /* another origin answered: not the twin */ }
    if (!ok) setLoaded({ key: frameKey, error: "无法加载场景文件。" });
  };

  return (
    <div className={"twin-stage" + (props.className ? ` ${props.className}` : "")}>
      {state !== "missing" && (
        <iframe
          key={frameKey}
          ref={frameRef}
          className={"twin-stage__frame" + (state === "ready" ? " is-ready" : "")}
          title="驿站数字孪生"
          src={src}
          onLoad={onLoad}
        />
      )}
      {state === "loading" && (
        <div className="twin-stage__cover"><Spinner label="正在加载孪生场景…" /></div>
      )}
      {state === "missing" && (
        <div className="twin-stage__cover">
          <div className="state-block" role="alert">
            <TriangleAlert size={30} className="state-block__icon state-block__icon--red" aria-hidden />
            <p className="state-block__title">孪生场景没有加载出来</p>
            <p className="state-block__detail">{loaded?.error}</p>
            <button type="button" className="btn btn--ghost" onClick={() => setAttempt((n) => n + 1)}>重试</button>
          </div>
        </div>
      )}
    </div>
  );
}

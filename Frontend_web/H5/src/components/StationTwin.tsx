import { useEffect, useMemo, useRef, useState, type SyntheticEvent } from "react";
import { TriangleAlert } from "lucide-react";
import { Spinner } from "./ui";
import { useStation } from "../station";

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
  const { mode } = useStation();
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<{ key: string; ok: boolean } | null>(null);
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const readyRef = useRef(false);
  const seekRef = useRef(props.seek);
  const playingRef = useRef(props.playing);
  seekRef.current = props.seek;
  playingRef.current = props.playing;

  const src = useMemo(() => {
    const query = new URLSearchParams({ embed: "card" });
    // Mock mode stays off the network, so the twin plays the replay bundled with it.
    if (mode === "mock") query.set("source", "replay");
    // Backend event ids are integers. Mock ids (evt_0001) do not exist there.
    else if (props.eventId && /^\d+$/.test(props.eventId)) query.set("event", props.eventId);
    return `${TWIN_PAGE}?${query.toString()}`;
  }, [mode, props.eventId]);

  // One frame per address and retry; a result only counts for the frame it came from.
  const frameKey = `${attempt}:${src}`;
  const state = loaded?.key !== frameKey ? "loading" : loaded.ok ? "ready" : "missing";

  const post = (message: Record<string, unknown>) => {
    frameRef.current?.contentWindow?.postMessage(message, window.location.origin);
  };

  useEffect(() => {
    readyRef.current = false;
  }, [frameKey]);

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.source !== frameRef.current?.contentWindow) return;
      const msg = event.data as { type?: string } | null;
      if (msg?.type !== "twin:ready") return;
      // Messages sent before the twin is ready are lost, so replay the latest state.
      readyRef.current = true;
      if (seekRef.current) post({ type: "twin:seek", ...seekRef.current });
      post({ type: "twin:play", on: playingRef.current });
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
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
    setLoaded({ key: frameKey, ok });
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
            <p className="state-block__detail">页面文件在仓库的 3D_generation 目录，随 H5 托管在 /twin3d/。</p>
            <button type="button" className="btn btn--ghost" onClick={() => setAttempt((n) => n + 1)}>重试</button>
          </div>
        </div>
      )}
    </div>
  );
}

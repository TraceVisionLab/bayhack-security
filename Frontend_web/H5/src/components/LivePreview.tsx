import { useEffect, useRef, useState } from "react";
import { cameras, type Role } from "../api/monitor";

// Keep the same point in a feed when moving between the overview and a device.
const starts = new Map<Role, number>();

export function LivePreview({ role }: { role: Role }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [state, setState] = useState<"loading" | "playing" | "blocked" | "error">("loading");
  const camera = cameras[role];

  function play() {
    const video = ref.current;
    if (!video) return;
    video.play().catch(error => {
      if (ref.current === video && error.name !== "AbortError") {
        setState(error.name === "NotAllowedError" ? "blocked" : "error");
      }
    });
  }

  useEffect(() => {
    setState("loading");
    play();
  }, [role]);

  return (
    <div className="live-preview">
      <video ref={ref} key={role} aria-label={camera.name + "实时画面"}
        src={import.meta.env.BASE_URL + "previews/" + camera.preview}
        autoPlay muted loop playsInline disablePictureInPicture
        onLoadedMetadata={({ currentTarget: video }) => {
          const now = performance.now();
          const start = starts.get(role);
          if (start === undefined) starts.set(role, now);
          else if (Number.isFinite(video.duration) && video.duration > 0) {
            video.currentTime = ((now - start) / 1000) % video.duration;
          }
        }}
        onPlaying={() => setState("playing")} onError={() => setState("error")} />
      {state === "playing" && <span className="live-preview__rec"><span className="rec-dot" />LIVE</span>}
      {state === "blocked" && <button className="live-preview__offline" onClick={play}>点击播放</button>}
      {state === "error" && <span className="live-preview__offline" role="status">画面暂不可用</span>}
    </div>
  );
}

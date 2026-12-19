import { useEffect, useRef } from "react";
import { SignalHigh, WifiOff } from "lucide-react";
import { clockLabel, seededRandom } from "../format";
import type { Camera } from "../api/types";

/**
 * Procedural "live" camera preview drawn on canvas: a dim interior scene with
 * shelving silhouettes, a moving detected person with a tracking box, scanline
 * shimmer and timestamp. Replaced by the real stream (WebRTC / FLV) when the
 * backend lands — the component contract stays the same.
 */
export function LivePreview(props: {
  camera: Camera;
  playing?: boolean;
  panX?: number;
  panY?: number;
  className?: string;
  showHud?: boolean;
}) {
  const { camera, playing = true, panX = 0, panY = 0, className, showHud = true } = props;
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const panRef = useRef({ x: panX, y: panY });
  panRef.current = { x: panX, y: panY };
  const online = camera.online === "online";

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const rand = seededRandom(camera.camera_id);
    const shelfCount = 3 + Math.floor(rand() * 2);
    const shelves = Array.from({ length: shelfCount }, (_, i) => ({
      x: 0.08 + i * (0.84 / shelfCount) + rand() * 0.03,
      w: 0.12 + rand() * 0.06,
      tone: rand(),
    }));
    const personPhase = rand() * Math.PI * 2;
    let raf = 0;
    let disposed = false;

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.max(2, Math.round(rect.width * dpr));
      canvas.height = Math.max(2, Math.round(rect.height * dpr));
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(canvas);

    const draw = (now: number) => {
      if (disposed) return;
      raf = requestAnimationFrame(draw);
      const w = canvas.width;
      const h = canvas.height;
      if (!w || !h) return;
      const pan = panRef.current;
      const t = now / 1000;

      // room gradient (ceiling → floor)
      const grad = ctx.createLinearGradient(0, 0, 0, h);
      grad.addColorStop(0, "#1a2233");
      grad.addColorStop(0.55, "#121926");
      grad.addColorStop(1, "#0a0e17");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, w, h);

      ctx.save();
      ctx.translate(pan.x * w * 0.06, pan.y * h * 0.06);

      // back wall panel lines
      ctx.strokeStyle = "rgba(148,180,220,0.10)";
      ctx.lineWidth = 1;
      for (let i = 1; i < 5; i++) {
        ctx.beginPath();
        ctx.moveTo((w / 5) * i, 0);
        ctx.lineTo((w / 5) * i, h * 0.62);
        ctx.stroke();
      }
      // floor perspective
      ctx.strokeStyle = "rgba(148,180,220,0.16)";
      for (let i = 0; i < 4; i++) {
        const y = h * (0.64 + i * 0.1);
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.moveTo(w * 0.5, h * 0.62);
      ctx.lineTo(-w * 0.2, h);
      ctx.moveTo(w * 0.5, h * 0.62);
      ctx.lineTo(w * 1.2, h);
      ctx.stroke();

      // shelving silhouettes with parcels
      for (const shelf of shelves) {
        const x = shelf.x * w;
        const sw = shelf.w * w;
        const top = h * 0.3;
        const bottom = h * 0.66;
        ctx.fillStyle = `rgba(23,32,48,${0.75 + shelf.tone * 0.2})`;
        ctx.fillRect(x, top, sw, bottom - top);
        ctx.strokeStyle = "rgba(160,190,230,0.35)";
        ctx.strokeRect(x, top, sw, bottom - top);
        for (let level = 1; level <= 3; level++) {
          const y = top + ((bottom - top) / 4) * level;
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.lineTo(x + sw, y);
          ctx.stroke();
          // parcels on the level above
          ctx.fillStyle = level % 2 ? "rgba(96,110,135,0.55)" : "rgba(70,84,112,0.55)";
          const pw = sw * 0.3;
          ctx.fillRect(x + sw * 0.08, y - (bottom - top) / 4 + 4, pw, (bottom - top) / 4 - 6);
          ctx.fillRect(x + sw * 0.55, y - (bottom - top) / 4 + 8, pw * 0.8, (bottom - top) / 4 - 10);
        }
      }

      // detected person strolling across the lower frame (only while playing)
      const px = playing
        ? w * (0.5 + 0.34 * Math.sin(t * 0.22 + personPhase))
        : w * 0.62;
      const py = h * 0.52 + Math.sin(t * 2.1 + personPhase) * (playing ? 2 : 0);
      const ph = h * 0.34;
      const pw = ph * 0.42;
      // shadow
      ctx.fillStyle = "rgba(0,0,0,0.35)";
      ctx.beginPath();
      ctx.ellipse(px, py + ph * 0.52, pw * 0.8, ph * 0.07, 0, 0, Math.PI * 2);
      ctx.fill();
      // body
      ctx.fillStyle = "#2b3d5c";
      ctx.beginPath();
      ctx.arc(px, py - ph * 0.34, ph * 0.11, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillRect(px - pw * 0.32, py - ph * 0.24, pw * 0.64, ph * 0.62);
      ctx.fillRect(px - pw * 0.3, py + ph * 0.36, pw * 0.24, ph * 0.16);
      ctx.fillRect(px + pw * 0.06, py + ph * 0.36, pw * 0.24, ph * 0.16);
      // tracking box
      ctx.strokeStyle = "rgba(110,190,255,0.9)";
      ctx.lineWidth = Math.max(1, w / 320);
      const bx = px - pw * 0.62;
      const by = py - ph * 0.52;
      const bw = pw * 1.24;
      const bh = ph * 1.06;
      ctx.strokeRect(bx, by, bw, bh);
      const corner = bw * 0.18;
      ctx.beginPath();
      ctx.moveTo(bx, by + corner); ctx.lineTo(bx, by); ctx.lineTo(bx + corner, by);
      ctx.moveTo(bx + bw - corner, by); ctx.lineTo(bx + bw, by); ctx.lineTo(bx + bw, by + corner);
      ctx.moveTo(bx + bw, by + bh - corner); ctx.lineTo(bx + bw, by + bh); ctx.lineTo(bx + bw - corner, by + bh);
      ctx.moveTo(bx + corner, by + bh); ctx.lineTo(bx, by + bh); ctx.lineTo(bx, by + bh - corner);
      ctx.stroke();
      ctx.fillStyle = "rgba(110,190,255,0.95)";
      ctx.font = `${Math.max(9, h * 0.045)}px ui-monospace, monospace`;
      ctx.fillText("P-OBJECT 98%", bx, by - 4);

      ctx.restore();

      // scanline shimmer + vignette
      const scanY = ((t * h * 0.12) % (h + 40)) - 20;
      const scan = ctx.createLinearGradient(0, scanY - 14, 0, scanY + 14);
      scan.addColorStop(0, "rgba(120,190,255,0)");
      scan.addColorStop(0.5, "rgba(120,190,255,0.07)");
      scan.addColorStop(1, "rgba(120,190,255,0)");
      ctx.fillStyle = scan;
      ctx.fillRect(0, scanY - 14, w, 28);
      const vig = ctx.createRadialGradient(w / 2, h / 2, h * 0.35, w / 2, h / 2, h * 0.95);
      vig.addColorStop(0, "rgba(0,0,0,0)");
      vig.addColorStop(1, "rgba(0,0,0,0.42)");
      ctx.fillStyle = vig;
      ctx.fillRect(0, 0, w, h);
    };
    raf = requestAnimationFrame(draw);
    const onVisibility = () => { if (document.hidden) cancelAnimationFrame(raf); else raf = requestAnimationFrame(draw); };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      disposed = true;
      cancelAnimationFrame(raf);
      observer.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [camera.camera_id, playing]);

  return (
    <div className={"live-preview" + (className ? ` ${className}` : "")}>
      <canvas ref={canvasRef} aria-hidden />
      {showHud && online && (
        <>
          <span className="live-preview__rec"><span className="rec-dot" />LIVE</span>
          <span className="live-preview__signal"><SignalHigh size={13} />{camera.signal_dbm ?? "—"} dBm</span>
        </>
      )}
      {!online && (
        <div className="live-preview__offline">
          <WifiOff size={22} aria-hidden />
          <strong>离线</strong>
          <span className="mono">{clockLabel(camera.last_seen_at)}</span>
        </div>
      )}
    </div>
  );
}

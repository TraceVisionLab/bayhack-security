import { useMemo } from "react";
import { ImageOff } from "lucide-react";
import { offsetLabel, seededRandom } from "../format";
import type { Evidence } from "../api/types";

/**
 * A keyframe still, rendered procedurally (seeded by evidence id + label) until
 * real media arrives via GET /evidence/{id}/media. Draws the shelf scene, the
 * detected person, a tracking box and the frame's offset clock.
 */
export function EvidenceFrame(props: { evidence: Evidence; className?: string }) {
  const { evidence, className } = props;
  const scene = useMemo(() => {
    const rand = seededRandom(evidence.evidence_id + (evidence.label ?? ""));
    return {
      personX: 0.3 + rand() * 0.4,
      personTone: rand(),
      parcels: Array.from({ length: 7 }, () => ({ x: rand() * 0.85, y: rand(), w: 0.06 + rand() * 0.08, h: 0.1 + rand() * 0.12 })),
      shelfLevel: 1 + Math.floor(rand() * 3),
      personId: evidence.label?.match(/P\d+/)?.[0] ?? "P001",
    };
  }, [evidence.evidence_id, evidence.label]);

  if (evidence.media_status === "missing") {
    return (
      <div className={"evidence-frame evidence-frame--missing" + (className ? ` ${className}` : "")} role="img" aria-label="关键帧媒体缺失">
        <ImageOff size={26} aria-hidden />
        <span>关键帧媒体缺失 · {evidence.evidence_id}</span>
      </div>
    );
  }

  const px = scene.personX * 100;
  const py = 34;
  const label = evidence.label && evidence.label.length > 18 ? `${evidence.label.slice(0, 18)}…` : evidence.label;
  return (
    <svg className={"evidence-frame" + (className ? ` ${className}` : "")} viewBox="0 0 100 62"
      role="img" aria-label={`关键帧 ${offsetLabel(evidence.offset_ms)}`}
      preserveAspectRatio="xMidYMid slice">
      <defs>
        <linearGradient id={`bg-${evidence.evidence_id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1b2436" />
          <stop offset="0.62" stopColor="#111826" />
          <stop offset="1" stopColor="#0a0e17" />
        </linearGradient>
      </defs>
      <rect width="100" height="62" fill={`url(#bg-${evidence.evidence_id})`} />
      {/* floor */}
      <path d="M0 52h100M12 62L42 52M88 62L58 52" stroke="rgba(148,180,220,0.18)" strokeWidth="0.4" />
      {/* shelf frame right */}
      <g stroke="rgba(170,200,240,0.5)" strokeWidth="0.5" fill="rgba(24,33,50,0.9)">
        <rect x="62" y="8" width="34" height="44" />
      </g>
      {[0, 1, 2, 3].map((i) => (
        <line key={i} x1="62" x2="96" y1={8 + i * 11} y2={8 + i * 11} stroke="rgba(170,200,240,0.5)" strokeWidth="0.5" />
      ))}
      {scene.parcels.map((p, i) => (
        <rect key={i} x={62 + p.x * 30} y={10 + p.y * 30} width={p.w * 34} height={p.h * 34}
          fill={i % 2 ? "rgba(110,96,72,0.85)" : "rgba(82,100,132,0.85)"} stroke="rgba(190,210,240,0.25)" strokeWidth="0.3" />
      ))}
      {/* person */}
      <g>
        <ellipse cx={px} cy={py + 17} rx="5" ry="1.2" fill="rgba(0,0,0,0.4)" />
        <circle cx={px} cy={py - 4} r="3.2" fill={scene.personTone > 0.5 ? "#31466a" : "#3c5a86"} />
        <rect x={px - 3.4} y={py - 1} width="6.8" height="12" rx="1.4" fill={scene.personTone > 0.5 ? "#2b3d5c" : "#35507a"} />
        <rect x={px - 3} y={py + 11} width="2.4" height="5" fill="#22334f" />
        <rect x={px + 0.8} y={py + 11} width="2.4" height="5" fill="#22334f" />
        {/* reaching arm toward shelf */}
        <line x1={px + 3} y1={py + 3} x2={Math.min(94, px + 12)} y2={py + 1} stroke="#35507a" strokeWidth="1.8" strokeLinecap="round" />
      </g>
      {/* tracking box */}
      <g stroke="#6ebeff" strokeWidth="0.7" fill="none">
        <rect x={px - 6} y={py - 8.5} width="13" height="25" strokeOpacity="0.9" />
        <path d={`M${px - 6} ${py - 4}v-4.5h4.5M${px + 7 - 4.5} ${py - 8.5}H${px + 7}v4.5M${px + 7} ${py + 12}v4.5h-4.5M${px - 6 + 4.5} ${py + 16.5}H${px - 6}v-4.5`} />
      </g>
      <text x={px - 6} y={py - 10.2} fill="#9fd4ff" fontSize="3.6" fontFamily="ui-monospace, monospace">
        {scene.personId} · 人物未确定
      </text>
      <text x="2.5" y="6" fill="rgba(210,228,250,0.75)" fontSize="4" fontFamily="ui-monospace, monospace">
        {offsetLabel(evidence.offset_ms)}
      </text>
      {label && (
        <text x="2.5" y="58.6" fill="rgba(170,205,245,0.65)" fontSize="3.4" fontFamily="ui-monospace, monospace">
          {label}
        </text>
      )}
      <rect width="100" height="62" fill="none" stroke="rgba(120,170,240,0.12)" />
    </svg>
  );
}

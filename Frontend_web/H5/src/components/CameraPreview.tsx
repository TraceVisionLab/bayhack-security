import { useState } from "react";
import { TriangleAlert } from "lucide-react";
import { cameraDef, type CameraRole } from "../station";

/**
 * Fixed-clip camera preview: loops the approved door/shelf sample with the
 * LIVE monitor treatment. This is scenery only — never event evidence.
 */
export function CameraPreview(props: {
  role: CameraRole;
  label?: string;
  className?: string;
  showHud?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const def = cameraDef(props.role);
  const src = `${import.meta.env.BASE_URL}previews/${props.role}.mp4`;
  return (
    <div className={"camera-preview" + (props.className ? ` ${props.className}` : "")}>
      {!failed ? (
        <video
          className="camera-preview__video"
          src={src}
          autoPlay
          muted
          loop
          playsInline
          preload="auto"
          aria-label={`${def.name}预览`}
          onError={() => setFailed(true)}
        />
      ) : (
        <div className="camera-preview__fallback" role="status">
          <TriangleAlert size={22} aria-hidden />
          <span>{def.name}预览暂时无法播放</span>
          <small>事件等真实数据不受影响</small>
        </div>
      )}
      {props.showHud !== false && !failed && (
        <span className="camera-preview__live" aria-hidden><i />LIVE</span>
      )}
      <span className="camera-preview__label">{props.label ?? def.name}</span>
    </div>
  );
}

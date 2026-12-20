import { useState } from "react";
import { agentMediaUrl } from "../api/agentClient";

export function PersonCover({ person }: { person: { cover_url: string | null; cover_available: boolean } }) {
  const src = agentMediaUrl(person.cover_url, person.cover_available);
  const [failed, setFailed] = useState<string | null>(null);
  if (!src || src === failed) return <small className="person-cover">暂无封面</small>;
  return <img className="person-cover" src={src} alt="人物封面" loading="lazy" onError={() => setFailed(src)} />;
}

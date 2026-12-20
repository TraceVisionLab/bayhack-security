import { mediaSrc, type PersonProfile } from "../api/monitor";

/** Person cover thumbnail; placeholder when the backend has no cover. */
export function PersonCover(props: {
  humanId: string;
  coverAvailable: boolean;
  coverUrl: string | null;
  className?: string;
}) {
  const src = props.coverAvailable ? mediaSrc(props.coverUrl) : null;
  if (src) {
    return <img className={"person-cover" + (props.className ? ` ${props.className}` : "")} src={src} alt={`${props.humanId}封面`} loading="lazy" />;
  }
  return (
    <span className={"person-cover person-cover--empty" + (props.className ? ` ${props.className}` : "")} aria-hidden>
      {props.humanId.slice(0, 1).toUpperCase()}
    </span>
  );
}

export type { PersonProfile };

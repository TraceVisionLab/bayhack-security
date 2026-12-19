// TraceScope Vision brand assets extracted from the supplied identity artwork.
// The white background is removed so the mark works on light H5 surfaces.

import logoTransparent from "../assets/logo-tracescope.png";
import logoMarkTransparent from "../assets/logo-tracescope-mark.png";

export function BrandMark(props: { size?: number; className?: string }) {
  const { size = 44, className } = props;
  return (
    <span
      className={"brand-mark-img" + (className ? ` ${className}` : "")}
      style={{ width: size, height: size }}
      role="img"
      aria-label="TraceScope Vision 标志"
    >
      <img src={logoMarkTransparent} alt="" draggable={false} />
    </span>
  );
}

export function BrandWordmark(props: {
  onClick?: () => void;
  tone?: "light" | "dark";
  ariaLabel?: string;
}) {
  const { onClick, tone = "dark", ariaLabel } = props;
  const img = (
    <img
      className="brand-wordmark__img"
      src={logoTransparent}
      alt="TraceScope Vision · 驿站追迹"
      draggable={false}
    />
  );
  if (onClick) {
    return (
      <button
        type="button"
        className={`brand-wordmark brand-wordmark--${tone}`}
        onClick={onClick}
        aria-label={ariaLabel ?? "TraceScope Vision · 驿站追迹"}
      >
        {img}
      </button>
    );
  }
  return <div className={`brand-wordmark brand-wordmark--${tone}`}>{img}</div>;
}

export const BRAND_SLOGAN = "让每一次寻找，都不再大海捞针";
export const BRAND_TAGLINE = "从寻找一件快递，到连接整个世界";

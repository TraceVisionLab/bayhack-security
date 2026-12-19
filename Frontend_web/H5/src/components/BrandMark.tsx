// ParTrace Vision brand assets — the official lockup artwork (ribbon "P" +
// ParTrace VISION lettering) processed into a transparent PNG in src/assets:
// the artwork's white ground is knocked out so the mark sits directly on the
// page surface (white header bar / light panels) with no pasted-on card.

import logoTransparent from "../assets/logo-partrace.png";
import logoMarkTransparent from "../assets/logo-mark.png";

export function BrandMark(props: { size?: number; className?: string }) {
  const { size = 44, className } = props;
  return (
    <span
      className={"brand-mark-img" + (className ? ` ${className}` : "")}
      style={{ width: size, height: size }}
      role="img"
      aria-label="ParTrace Vision 标志"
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
      alt="ParTrace Vision · 驿站追迹"
      draggable={false}
    />
  );
  if (onClick) {
    return (
      <button
        type="button"
        className={`brand-wordmark brand-wordmark--${tone}`}
        onClick={onClick}
        aria-label={ariaLabel ?? "ParTrace Vision · 驿站追迹"}
      >
        {img}
      </button>
    );
  }
  return <div className={`brand-wordmark brand-wordmark--${tone}`}>{img}</div>;
}

export const BRAND_SLOGAN = "让每一次寻找，都不再大海捞针";
export const BRAND_TAGLINE = "从寻找一件快递，到连接整个世界";

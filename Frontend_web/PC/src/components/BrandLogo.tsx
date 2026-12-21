interface BrandLogoProps {
  /** dark：深色面上使用；light：浅色面上使用（仅影响字标颜色，图形两端一致） */
  tone?: 'dark' | 'light'
  /** 图形尺寸：方形盒子，内部等比缩放（与 H5 端渲染方式一致） */
  className?: string
}

/** 与 H5 端共用同一份品牌图形资产，保证两端图标完全一致 */
const MARK_SRC = `${import.meta.env.BASE_URL}assets/logo-tracescope-mark.png`
const MARK_W = 775
const MARK_H = 650

/**
 * 品牌标识：图形 + 字标。
 * 图形直接使用 H5 端的 `logo-tracescope-mark.png`（透明底原始资产），
 * 按 H5 的方式渲染：方形盒子 + object-contain 等比缩放。
 * 字标沿用品牌规范的「Trace + Scope」双色与 VISION 小字。
 */
export function BrandLogo({ tone = 'dark', className = 'h-8 w-8' }: BrandLogoProps) {
  const isDark = tone === 'dark'
  return (
    <span className="inline-flex items-center gap-2.5">
      <span className={`inline-grid shrink-0 place-items-center ${className}`}>
        <img
          src={MARK_SRC}
          alt=""
          width={MARK_W}
          height={MARK_H}
          className="h-full w-full object-contain"
          aria-hidden="true"
          draggable={false}
        />
      </span>
      <span className="flex flex-col leading-none">
        <span className="text-sm font-bold tracking-tight md:text-base">
          <span className={isDark ? 'text-white' : 'text-ink'}>Trace</span>
          <span className={isDark ? 'text-brand-cyan' : 'text-accent'}>Scope</span>
        </span>
        <span
          className={`mt-1 text-[9px] font-semibold uppercase tracking-[0.34em] ${
            isDark ? 'text-brand-cyan' : 'text-accent'
          }`}
        >
          Vision
        </span>
      </span>
    </span>
  )
}

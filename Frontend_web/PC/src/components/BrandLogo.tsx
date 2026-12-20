interface BrandLogoProps {
  /** dark：深色面上使用（浅色取景框）；light：浅色面上使用（深蓝取景框） */
  tone?: 'dark' | 'light'
  /** 图形高度，字标随图形等比 */
  className?: string
}

const MARK = {
  dark: '/assets/mark-on-dark.png',
  light: '/assets/mark-on-light.png',
} as const

/**
 * 品牌标识：真实品牌图形 + 字标。
 * 图形取自 brand-variants.png 的浅底版（抠白底，四角取景框、轨道、光点完整），
 * 深色面版本把四角取景框改为浅色；字标按品牌规范用「Trace + Scope」双色与 VISION 小字。
 */
export function BrandLogo({ tone = 'dark', className = 'h-7 w-auto md:h-8' }: BrandLogoProps) {
  const isDark = tone === 'dark'
  return (
    <span className="inline-flex items-center gap-2.5">
      <img
        src={MARK[tone]}
        alt=""
        width={259}
        height={192}
        className={className}
        aria-hidden="true"
      />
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

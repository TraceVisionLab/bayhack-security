import { ArrowUp } from 'lucide-react'
import { useEffect, useState } from 'react'
import { H5_ENTRY, NAV_LINKS } from '../data/content'
import { useRailMode } from '../lib/useRailMode'
import { BrandLogo } from './BrandLogo'
import { ExternalEntry } from './ExternalEntry'

const SECTION_IDS = NAV_LINKS.map((item) => item.href.slice(1))

/**
 * 右侧固定侧边导航（桌面端）。
 * 首屏隐藏（由顶部导航承担），滚动超过阈值后滑入接管。
 * 结构：品牌标识 → 章节列表（当前章节高亮）→ H5 入口 + 回到顶部。
 * 当前章节用滚动位置判定：视口上部 35% 处落在哪个章节，就高亮哪个。
 */
export function SideNav() {
  const [active, setActive] = useState('')
  const rail = useRailMode()

  useEffect(() => {
    let raf = 0

    const update = () => {
      raf = 0
      const probe = window.scrollY + window.innerHeight * 0.35
      let current = ''
      for (const id of SECTION_IDS) {
        const el = document.getElementById(id)
        if (el && el.offsetTop <= probe) current = id
      }
      setActive(current)
    }

    const onScroll = () => {
      if (!raf) raf = window.requestAnimationFrame(update)
    }

    update()
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll)
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', onScroll)
      if (raf) window.cancelAnimationFrame(raf)
    }
  }, [])

  return (
    <aside
      aria-label="侧边导航"
      className={`fixed inset-y-0 right-0 z-50 hidden w-52 flex-col border-l border-line-dark bg-graphite-950/95 backdrop-blur-md transition-all duration-300 lg:flex ${
        rail
          ? 'visible translate-x-0 opacity-100'
          : 'pointer-events-none invisible translate-x-full opacity-0'
      }`}
    >
      <div className="px-5 pt-6">
        <a href="#top" aria-label="TraceScope Vision · 回到顶部">
          <BrandLogo tone="dark" className="h-7 w-auto" />
        </a>
      </div>

      <nav aria-label="章节导航" className="mt-8 flex-1 px-3">
        <ul className="space-y-1">
          {NAV_LINKS.map((item, i) => {
            const on = active === item.href.slice(1)
            return (
              <li key={item.href}>
                <a
                  href={item.href}
                  aria-current={on ? 'true' : undefined}
                  className={`flex items-center gap-3 rounded-md px-3 py-2.5 text-sm transition-colors ${
                    on
                      ? 'bg-white/[0.06] text-white'
                      : 'text-mist-mid hover:bg-white/[0.04] hover:text-white'
                  }`}
                >
                  <span
                    className={`font-mono text-[11px] tabular-nums ${
                      on ? 'text-accent-cyan' : 'text-mist-soft'
                    }`}
                  >
                    {String(i + 1).padStart(2, '0')}
                  </span>
                  <span className="flex-1">{item.label}</span>
                  <span
                    aria-hidden="true"
                    className={`h-4 w-[2px] rounded-full transition-opacity ${
                      on ? 'bg-accent-bright opacity-100' : 'opacity-0'
                    }`}
                  />
                </a>
              </li>
            )
          })}
        </ul>
      </nav>

      <div className="space-y-3 border-t border-line-dark px-4 py-5">
        <ExternalEntry
          variant="solid"
          label={H5_ENTRY.shortLabel}
          block
          className="!px-4 !py-2.5 !text-sm"
        />
        <a
          href="#top"
          className="flex items-center justify-center gap-1 text-[13px] text-mist-mid transition-colors hover:text-white"
        >
          回到顶部
          <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
        </a>
      </div>
    </aside>
  )
}

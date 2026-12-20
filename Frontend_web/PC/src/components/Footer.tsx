import { ArrowUpRight } from 'lucide-react'
import { NAV_LINKS } from '../data/content'
import { BrandMark } from './BrandMark'

/** 页脚：品牌一句话 + 锚点导航 + 边界声明。 */
export function Footer() {
  return (
    <footer className="border-t border-line-light bg-concrete py-12">
      <div className="mx-auto w-full max-w-content px-6 md:px-8">
        <div className="flex flex-col gap-8 md:flex-row md:items-start md:justify-between">
          <div className="max-w-sm">
            <div className="flex items-center gap-2.5">
              <BrandMark className="h-7 w-7" />
              <span className="text-sm font-semibold text-ink">
                TraceScope <span className="text-brand-blue">Vision</span>
              </span>
            </div>
            <p className="mt-3 text-sm leading-relaxed text-ink-mid">
              让每一次寻找，都不再大海捞针。
            </p>
            <p className="mt-1 font-mono text-xs tracking-[0.06em] text-ink-soft">
              Anything You Need to Find. Anywhere You Need to Look.
            </p>
          </div>

          <nav aria-label="页脚导航">
            <ul className="flex flex-wrap gap-x-6 gap-y-2">
              {NAV_LINKS.map((item) => (
                <li key={item.href}>
                  <a
                    href={item.href}
                    className="text-sm text-ink-mid transition-colors hover:text-ink"
                  >
                    {item.label}
                  </a>
                </li>
              ))}
            </ul>
            <a
              href="#product"
              className="mt-4 inline-flex items-center gap-1 text-sm font-semibold text-accent transition-opacity hover:opacity-80"
            >
              预约演示
              <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          </nav>
        </div>

        <p className="mt-10 border-t border-line-light pt-6 text-xs leading-relaxed text-ink-soft">
          公共安全相关能力仅在合法授权、权限管理与人工核验前提下使用；技术辅助判断，不取代专业结论。
          <span className="ml-2 font-mono">© 2026 TraceScope Vision</span>
        </p>
      </div>
    </footer>
  )
}

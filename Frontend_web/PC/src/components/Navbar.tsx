import { ArrowUpRight, Menu, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { H5_ENTRY, H5_URL, NAV_LINKS } from '../data/content'
import { BrandLogo } from './BrandLogo'

/**
 * 顶部栏（仅移动端）。
 * 桌面端的导航在右侧 SideNav，这里只负责小屏：标识 + 汉堡菜单。
 */
export function Navbar() {
  const [open, setOpen] = useState(false)
  const [scrolled, setScrolled] = useState(false)

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24)
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  // 移动端菜单展开时锁定背景滚动
  useEffect(() => {
    document.body.style.overflow = open ? 'hidden' : ''
    return () => {
      document.body.style.overflow = ''
    }
  }, [open])

  return (
    <header
      className={`fixed inset-x-0 top-0 z-50 transition-colors duration-300 lg:hidden ${
        scrolled ? 'bg-graphite-950/85 backdrop-blur-md' : 'bg-transparent'
      }`}
    >
      <div className="mx-auto flex w-full max-w-7xl items-center justify-between px-6 py-4 md:px-8">
        <a href="#top" aria-label="TraceScope Vision · 回到顶部">
          <BrandLogo tone="dark" className="h-7 w-auto" />
        </a>

        <button
          type="button"
          className="grid h-10 w-10 place-items-center rounded-full border border-line-mid text-white"
          aria-expanded={open}
          aria-controls="mobile-nav"
          aria-label={open ? '关闭菜单' : '打开菜单'}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
        </button>
      </div>

      {open ? (
        <nav
          id="mobile-nav"
          aria-label="移动端导航"
          className="border-t border-line-dark bg-graphite-950 px-6 pb-8 pt-4"
        >
          <ul className="flex flex-col">
            {NAV_LINKS.map((item) => (
              <li key={item.href} className="border-b border-line-dark">
                <a
                  href={item.href}
                  className="block py-3.5 text-base text-white/80 transition-colors hover:text-white"
                  onClick={() => setOpen(false)}
                >
                  {item.label}
                </a>
              </li>
            ))}
            <li className="border-b border-line-dark">
              <a
                href="#top"
                className="block py-3.5 text-base text-white/80 transition-colors hover:text-white"
                onClick={() => setOpen(false)}
              >
                回到顶部
              </a>
            </li>
          </ul>
          <a
            href={H5_URL}
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => setOpen(false)}
            className="mt-5 inline-flex w-full items-center justify-center gap-1.5 rounded-full bg-gradient-to-r from-brand-deep to-brand-blue px-6 py-3 text-sm font-semibold text-white"
          >
            {H5_ENTRY.shortLabel}
            <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
            <span className="sr-only">（新窗口打开）</span>
          </a>
        </nav>
      ) : null}
    </header>
  )
}

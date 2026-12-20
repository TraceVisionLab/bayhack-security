import { useCallback, useEffect, useRef, useState } from 'react'
import { PRODUCT } from '../data/content'
import { ExternalEntry } from './ExternalEntry'
import { Reveal } from './Reveal'
import { Section, SectionHead } from './Section'

/**
 * 06 PRODUCT —— 真实应用界面。
 * 横向轨道：桌面端可拖拽/滚轮横向浏览，移动端原生滑动 + snap。
 * 下方进度条按当前卡片索引点亮，不做滚动劫持。
 */
export function Product() {
  const trackRef = useRef<HTMLDivElement>(null)
  const [index, setIndex] = useState(0)

  const onScroll = useCallback(() => {
    const el = trackRef.current
    if (!el) return
    const first = el.firstElementChild as HTMLElement | null
    if (!first) return
    const step = first.offsetWidth + 20
    setIndex(Math.min(PRODUCT.shots.length - 1, Math.max(0, Math.round(el.scrollLeft / step))))
  }, [])

  useEffect(() => {
    const el = trackRef.current
    if (!el) return
    el.addEventListener('scroll', onScroll, { passive: true })
    return () => el.removeEventListener('scroll', onScroll)
  }, [onScroll])

  const scrollTo = (i: number) => {
    const el = trackRef.current
    const first = el?.firstElementChild as HTMLElement | null
    if (!el || !first) return
    el.scrollTo({ left: (first.offsetWidth + 20) * i, behavior: 'smooth' })
  }

  return (
    <Section id="product" tone="graphite">
      <SectionHead eyebrow={PRODUCT.eyebrow} title={PRODUCT.title} lead={PRODUCT.lead} dark />

      <Reveal>
        <div
          ref={trackRef}
          className="no-scrollbar mt-10 flex snap-x snap-mandatory gap-5 overflow-x-auto pb-2 lg:mt-14"
        >
          {PRODUCT.shots.map((shot) => (
            <figure
              key={shot.src}
              className="w-[240px] shrink-0 snap-start overflow-hidden rounded-[30px] border-[8px] border-graphite-950 bg-white shadow-[0_18px_50px_rgba(0,0,0,0.55)]"
            >
              <img src={shot.src} alt={shot.alt} loading="lazy" className="h-auto w-full" />
              <figcaption className="border-t border-line-light bg-white px-3 py-2.5 text-xs text-ink-mid">
                {shot.cap}
              </figcaption>
            </figure>
          ))}
        </div>
      </Reveal>

      {/* 进度指示：可点击跳转 */}
      <div className="mt-7 flex gap-2" role="tablist" aria-label="界面切换">
        {PRODUCT.shots.map((shot, i) => (
          <button
            key={shot.src}
            type="button"
            role="tab"
            aria-selected={i === index}
            aria-label={`查看 ${shot.alt}`}
            onClick={() => scrollTo(i)}
            className={`h-[3px] flex-1 rounded-sm transition-colors ${
              i === index ? 'bg-accent-bright' : 'bg-graphite-600'
            }`}
          />
        ))}
      </div>

      {/* 真实产品入口：看完界面直接进 H5 操作 */}
      <div className="mt-10 flex justify-center">
        <ExternalEntry />
      </div>
    </Section>
  )
}

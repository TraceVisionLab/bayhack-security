import { useEffect, useRef, useState } from 'react'
import { STORY } from '../data/content'
import { Reveal } from './Reveal'
import { Section, SectionHead } from './Section'

/**
 * 02 STORY —— 六章故事链。
 * 逐章点亮用 IntersectionObserver 实现：哪一拍进入视口中部，哪一拍就是激活态。
 * 不做滚动劫持，滚动条始终由用户掌控。
 */
export function Story() {
  const [active, setActive] = useState(0)
  const itemRefs = useRef<(HTMLLIElement | null)[]>([])

  useEffect(() => {
    const els = itemRefs.current.filter((el): el is HTMLLIElement => el !== null)
    if (!els.length) return

    const io = new IntersectionObserver(
      (entries) => {
        // 取当前与视口中部带相交且最靠前的一项
        const visible = entries
          .filter((e) => e.isIntersecting)
          .map((e) => els.indexOf(e.target as HTMLLIElement))
          .filter((i) => i >= 0)
        if (visible.length) setActive(Math.min(...visible))
      },
      { rootMargin: '-45% 0px -45% 0px', threshold: 0 },
    )

    els.forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [])

  return (
    <Section id="story" tone="concrete">
      <SectionHead eyebrow={STORY.eyebrow} title={STORY.title} lead={STORY.lead} />

      <ol className="mt-10 grid gap-3 sm:grid-cols-2 lg:mt-14 lg:grid-cols-3">
        {STORY.beats.map((beat, i) => {
          const isOn = i === active
          return (
            <li
              key={beat.idx}
              ref={(el) => {
                itemRefs.current[i] = el
              }}
              className="list-none"
            >
              <Reveal delay={i * 0.06} className="h-full">
                <article
                  className={`flex h-full min-h-[168px] flex-col rounded-card border p-5 transition-colors duration-300 ${
                    isOn
                      ? 'border-accent bg-white shadow-[inset_0_0_0_1px_var(--accent)]'
                      : 'border-line-light bg-white hover:border-ink-soft'
                  }`}
                >
                  <span
                    className={`font-mono text-[11px] font-medium tabular-nums tracking-[0.08em] ${
                      isOn ? 'text-accent' : 'text-ink-soft'
                    }`}
                  >
                    {beat.idx}
                  </span>
                  <h3 className="mt-3 text-lg font-bold tracking-tight text-ink">{beat.name}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-ink-mid">{beat.text}</p>
                </article>
              </Reveal>
            </li>
          )
        })}
      </ol>
    </Section>
  )
}

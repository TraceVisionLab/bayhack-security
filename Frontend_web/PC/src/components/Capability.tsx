import { CAPABILITY } from '../data/content'
import { Reveal } from './Reveal'
import { Section, SectionHead } from './Section'

/** span → 栅格跨度：卡片大小即能力权重，末行不留空 */
const SPAN_CLASS: Record<number, string> = {
  1: 'lg:col-span-1',
  2: 'sm:col-span-2',
  3: 'sm:col-span-2 lg:col-span-3',
}

/**
 * 05 CAPABILITY —— Bento 网格。
 * 深色卡承载最核心的数字，数字用唯一强调色。
 */
export function Capability() {
  return (
    <Section id="capability" tone="concrete">
      <SectionHead eyebrow={CAPABILITY.eyebrow} title={CAPABILITY.title} lead={CAPABILITY.lead} />

      <div className="mt-10 grid gap-3 sm:grid-cols-2 lg:mt-14 lg:grid-cols-4">
        {CAPABILITY.tiles.map((tile, i) => (
          <Reveal key={tile.title} delay={i * 0.06} className={SPAN_CLASS[tile.span]}>
            <article
              className={`flex h-full min-h-[148px] flex-col justify-between rounded-card border p-5 md:p-6 ${
                tile.dark
                  ? 'border-graphite-900 bg-graphite-900 text-mist'
                  : 'border-line-light bg-white text-ink'
              }`}
            >
              {tile.kind === 'stat' ? (
                <>
                  <div>
                    <p
                      className={`text-4xl font-bold leading-none tracking-[-0.04em] md:text-5xl ${
                        tile.dark ? 'text-accent-cyan' : 'text-accent'
                      }`}
                    >
                      {tile.num}
                    </p>
                    <p className={`mt-2 text-[13px] ${tile.dark ? 'text-mist-mid' : 'text-ink-soft'}`}>
                      {tile.cap}
                    </p>
                  </div>
                  <h3 className="mt-6 text-lg font-bold tracking-tight">{tile.title}</h3>
                </>
              ) : (
                <>
                  <h3 className="text-lg font-bold tracking-tight">{tile.title}</h3>
                  <p
                    className={`mt-3 text-[13px] leading-relaxed ${
                      tile.dark ? 'text-mist-mid' : 'text-ink-mid'
                    }`}
                  >
                    {tile.text}
                  </p>
                </>
              )}
            </article>
          </Reveal>
        ))}
      </div>
    </Section>
  )
}

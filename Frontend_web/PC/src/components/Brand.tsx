import { BRAND } from '../data/content'
import { Reveal } from './Reveal'
import { Section, SectionHead } from './Section'

/** 09 BRAND —— 品牌资产与配色样板，把视觉纪律公开出来。 */
export function Brand() {
  return (
    <Section id="brand" tone="concrete">
      <SectionHead eyebrow={BRAND.eyebrow} title={BRAND.title} lead={BRAND.lead} />

      <Reveal>
        <div className="mt-8 flex flex-wrap gap-2.5">
          {BRAND.swatches.map((sw) => (
            <div
              key={sw.name}
              className="w-[120px] overflow-hidden rounded-lg border border-line-light bg-white"
            >
              <div className="h-14 border-b border-line-light" style={{ background: sw.chip }} />
              <div className="px-2.5 py-2 text-[10.5px] leading-snug text-ink-mid">
                <b className="block text-[11px] text-ink">{sw.name}</b>
                <span className="font-mono">{sw.hex}</span> · {sw.use}
              </div>
            </div>
          ))}
        </div>
      </Reveal>

      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        {BRAND.assets.map((asset, i) => (
          <Reveal
            key={asset.src}
            delay={i * 0.06}
            className={'full' in asset && asset.full ? 'lg:col-span-2' : undefined}
          >
            <figure
              className={`flex min-h-[210px] items-center justify-center rounded-card border border-line-light p-5 ${
                asset.dark ? 'bg-graphite-950' : 'bg-white'
              }`}
            >
              <img
                src={asset.src}
                alt={asset.alt}
                loading="lazy"
                className="max-h-[180px] w-auto max-w-[92%] object-contain"
              />
            </figure>
          </Reveal>
        ))}
      </div>
    </Section>
  )
}

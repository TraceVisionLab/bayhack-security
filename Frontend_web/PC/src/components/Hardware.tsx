import { HARDWARE } from '../data/content'
import { Reveal } from './Reveal'
import { Section, SectionHead } from './Section'

/**
 * 04 HARDWARE —— 整机组装演示。
 * 只讲「整机怎么装起来」；逐部件拆解见独立的 TeardownSection。
 */
export function Hardware() {
  return (
    <Section id="hardware" tone="deep">
      <SectionHead eyebrow={HARDWARE.eyebrow} title={HARDWARE.title} lead={HARDWARE.lead} dark />

      <Reveal>
        <figure className="mt-10 lg:mt-14">
          <div className="overflow-hidden rounded-card border border-line-dark bg-graphite-900">
            <video
              className="aspect-video w-full object-cover"
              src={HARDWARE.assembly.src}
              poster={HARDWARE.assembly.poster}
              autoPlay
              loop
              muted
              playsInline
              preload="metadata"
              aria-label={HARDWARE.assembly.alt}
            />
          </div>
          <figcaption className="mt-3 flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <span className="font-mono text-xs uppercase tracking-[0.16em] text-mist-soft">
              {HARDWARE.assembly.label}
            </span>
            <span className="text-sm text-mist-mid">{HARDWARE.assembly.caption}</span>
          </figcaption>
        </figure>
      </Reveal>

      <Reveal delay={0.1}>
        <div className="mt-10 grid gap-4 sm:grid-cols-3 lg:mt-14">
          {HARDWARE.specs.map((item) => (
            <div key={item.k} className="border-t border-line-dark pt-4">
              <p className="text-sm font-semibold text-white">{item.k}</p>
              <p className="mt-1.5 text-sm leading-relaxed text-mist-mid">{item.v}</p>
            </div>
          ))}
        </div>
      </Reveal>
    </Section>
  )
}

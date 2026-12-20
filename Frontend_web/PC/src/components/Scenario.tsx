import { Activity, Building2, Home, Package } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { SCENARIO } from '../data/content'
import { Reveal } from './Reveal'
import { Section, SectionHead } from './Section'

const ICONS: Record<string, LucideIcon> = {
  package: Package,
  building: Building2,
  hospital: Activity,
  home: Home,
}

/** 07 SCENARIO —— 四类落地场景，把愿景收敛到现实。 */
export function Scenario() {
  return (
    <Section id="scenario" tone="concreteDim">
      <SectionHead eyebrow={SCENARIO.eyebrow} title={SCENARIO.title} lead={SCENARIO.lead} />

      <div className="mt-10 grid gap-3 sm:grid-cols-2 lg:mt-14 lg:grid-cols-4">
        {SCENARIO.scenes.map((scene, i) => {
          const Icon = ICONS[scene.icon] ?? Package
          return (
            <Reveal key={scene.name} delay={i * 0.06} className="h-full">
              <article className="flex h-full min-h-[180px] flex-col rounded-card border border-line-light bg-white p-6">
                <Icon className="h-6 w-6 text-accent" aria-hidden="true" />
                <h3 className="mt-4 text-lg font-bold tracking-tight text-ink">{scene.name}</h3>
                <p className="mt-2 text-[13px] leading-relaxed text-ink-mid">{scene.text}</p>
              </article>
            </Reveal>
          )
        })}
      </div>

      <p className="mt-8 border-l-2 border-ink-soft pl-3 text-[13px] leading-relaxed text-ink-soft">
        {SCENARIO.disclaimer}
      </p>
    </Section>
  )
}

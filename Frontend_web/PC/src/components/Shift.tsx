import { SHIFT } from '../data/content'
import { Reveal } from './Reveal'
import { Section, SectionHead } from './Section'

interface ShiftCardProps {
  label: string
  title: string
  items: readonly { k: string; v: string }[]
  dark?: boolean
}

function ShiftCard({ label, title, items, dark = false }: ShiftCardProps) {
  return (
    <article
      className={`flex h-full flex-col rounded-card border p-6 md:p-8 ${
        dark ? 'border-graphite-900 bg-graphite-900 text-mist' : 'border-line-light bg-white text-ink'
      }`}
    >
      <p
        className={`text-[11px] font-semibold uppercase tracking-[0.12em] ${
          dark ? 'text-mist-soft' : 'text-ink-soft'
        }`}
      >
        {label}
      </p>
      <h3 className="mt-3 text-2xl font-bold tracking-tight md:text-[26px]">{title}</h3>

      <ul className="mt-5 flex-1">
        {items.map((item) => (
          <li
            key={item.k}
            className={`flex gap-3 border-t py-3 text-sm leading-relaxed ${
              dark ? 'border-line-dark text-mist-mid' : 'border-line-light text-ink-mid'
            }`}
          >
            <span
              className={`w-12 shrink-0 font-semibold ${dark ? 'text-accent-cyan' : 'text-ink'}`}
            >
              {item.k}
            </span>
            <span>{item.v}</span>
          </li>
        ))}
      </ul>
    </article>
  )
}

/** 03 SHIFT —— 过去 / 现在对照，全页的转折点。 */
export function Shift() {
  return (
    <Section id="shift" tone="concreteDim">
      <SectionHead eyebrow={SHIFT.eyebrow} title={SHIFT.title} lead={SHIFT.lead} />

      <div className="mt-10 grid gap-4 lg:mt-14 lg:grid-cols-2 lg:gap-6">
        <Reveal className="h-full">
          <ShiftCard
            label={SHIFT.before.label}
            title={SHIFT.before.title}
            items={SHIFT.before.items}
          />
        </Reveal>
        <Reveal delay={0.08} className="h-full">
          <ShiftCard
            label={SHIFT.after.label}
            title={SHIFT.after.title}
            items={SHIFT.after.items}
            dark
          />
        </Reveal>
      </div>
    </Section>
  )
}

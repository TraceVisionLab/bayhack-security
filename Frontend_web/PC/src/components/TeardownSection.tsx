import { TEARDOWN } from '../data/content'
import { Reveal } from './Reveal'
import { Section, SectionHead } from './Section'
import { Teardown } from './Teardown'

/** 04b TEARDOWN —— 拆解讲解独立成区，模块本身见 Teardown.tsx。 */
export function TeardownSection() {
  return (
    <Section id="teardown" tone="deep">
      <SectionHead eyebrow={TEARDOWN.eyebrow} title={TEARDOWN.title} lead={TEARDOWN.lead} dark />

      <Reveal>
        <div className="mt-10 lg:mt-14">
          <Teardown />
          <p className="mt-4 text-[13px] text-mist-soft">{TEARDOWN.hint}</p>
        </div>
      </Reveal>
    </Section>
  )
}

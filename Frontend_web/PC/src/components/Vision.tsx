import { VISION } from '../data/content'
import { ExternalEntry } from './ExternalEntry'
import { Reveal } from './Reveal'

/** 08 VISION —— 愿景收尾，全页情绪最高点。 */
export function Vision() {
  return (
    <section
      id="vision"
      className="relative bg-graphite-950 py-28 text-center text-white md:py-40"
      style={{
        backgroundImage:
          'radial-gradient(ellipse 50% 40% at 50% 50%, rgba(47,139,255,0.12), transparent 70%)',
      }}
    >
      <div className="mx-auto w-full max-w-content px-6 md:px-8">
        <Reveal>
          <p className="mx-auto max-w-4xl text-3xl font-bold leading-[1.15] tracking-[-0.035em] md:text-5xl lg:text-6xl">
            {VISION.lines.map((line) => (
              <span key={line} className="block">
                {line}
              </span>
            ))}
          </p>
        </Reveal>

        <div className="mx-auto my-8 h-[2px] w-14 bg-accent-bright" aria-hidden="true" />

        <Reveal delay={0.1}>
          <p className="text-sm tracking-[0.1em] text-mist-soft">{VISION.tagline}</p>
        </Reveal>

        <Reveal delay={0.2}>
          <div className="mt-10 flex justify-center">
            <ExternalEntry />
          </div>
        </Reveal>
      </div>
    </section>
  )
}

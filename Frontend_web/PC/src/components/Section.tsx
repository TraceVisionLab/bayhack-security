import type { ReactNode } from 'react'

type Tone = 'concrete' | 'concreteDim' | 'graphite' | 'deep'

interface SectionProps {
  id?: string
  /** 底色：混凝土浅灰 / 石墨黑；深浅交替建立节奏 */
  tone?: Tone
  /** 纵向留白密度 */
  size?: 'md' | 'lg'
  className?: string
  children: ReactNode
}

const TONE_CLASS: Record<Tone, string> = {
  concrete: 'bg-concrete text-ink',
  concreteDim: 'bg-concrete-dim text-ink',
  graphite: 'bg-graphite-900 text-mist',
  deep: 'bg-graphite-950 text-mist',
}

const SIZE_CLASS: Record<'md' | 'lg', string> = {
  md: 'py-16 md:py-24',
  lg: 'py-20 md:py-32',
}

/** 区块容器：统一最大宽度、水平留白与深浅底色，避免各区块各写一套。 */
export function Section({ id, tone = 'concrete', size = 'lg', className = '', children }: SectionProps) {
  return (
    <section id={id} className={`relative ${TONE_CLASS[tone]} ${SIZE_CLASS[size]} ${className}`}>
      <div className="mx-auto w-full max-w-content px-6 md:px-8">{children}</div>
    </section>
  )
}

interface SectionHeadProps {
  eyebrow: string
  title: string
  lead?: string
  dark?: boolean
}

/** 区块头部：眉标 + 标题 + 导语，三件套全站一致。眉标用等宽字体做技术感标注。 */
export function SectionHead({ eyebrow, title, lead, dark = false }: SectionHeadProps) {
  return (
    <div className="max-w-2xl">
      <p
        className={`font-mono text-xs font-medium uppercase tracking-[0.16em] ${
          dark ? 'text-mist-soft' : 'text-ink-soft'
        }`}
      >
        {eyebrow}
      </p>
      <h2
        className={`mt-3 text-3xl font-bold leading-[1.14] tracking-[-0.03em] md:text-5xl ${
          dark ? 'text-white' : 'text-ink'
        }`}
      >
        {title}
      </h2>
      {lead ? (
        <p className={`mt-4 text-base leading-relaxed ${dark ? 'text-mist-mid' : 'text-ink-mid'}`}>
          {lead}
        </p>
      ) : null}
    </div>
  )
}

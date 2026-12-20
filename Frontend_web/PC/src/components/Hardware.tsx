import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { HARDWARE, type HwPart } from '../data/content'
import { useReducedMotion } from '../lib/useReducedMotion'
import { Reveal } from './Reveal'
import { Section, SectionHead } from './Section'

type VariantKey = 'orange' | 'black'

/** 聚焦时的放大倍数 */
const K = 1.8
/** 指针悬停时的最大倾斜角（度） */
const TILT_DEG = 5

const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v))

/**
 * 04 HARDWARE —— 爆炸图拆解讲解。
 * 交互：点热点或部件清单聚焦 → 画面放大并把热点推向说明卡对侧 → 打开说明卡。
 * 键盘：←/→ 逐个浏览，Esc 关闭并把焦点还给热点。
 * reduced-motion：不做倾斜与缩放过渡，直接切换状态。
 */
export function Hardware() {
  const reduced = useReducedMotion()
  const [variant, setVariant] = useState<VariantKey>('orange')
  const [activeId, setActiveId] = useState<string | null>(null)
  const [tilt, setTilt] = useState({ x: 0, y: 0 })
  const [duration, setDuration] = useState(0.18)

  const animatingRef = useRef(false)
  const timerRef = useRef<number | undefined>(undefined)
  const hotRefs = useRef<Record<string, HTMLButtonElement | null>>({})

  const parts = HARDWARE.parts[variant]
  const activeIdx = parts.findIndex((p) => p.id === activeId)
  const active: HwPart | null = activeIdx >= 0 ? parts[activeIdx] : null

  useEffect(() => () => window.clearTimeout(timerRef.current), [])

  const animate = useCallback(
    (ms: number) => {
      const dur = reduced ? 0 : ms
      setDuration(dur / 1000)
      animatingRef.current = dur > 0
      window.clearTimeout(timerRef.current)
      timerRef.current = window.setTimeout(() => {
        animatingRef.current = false
        setDuration(0.18)
      }, dur + 50)
    },
    [reduced],
  )

  const open = useCallback(
    (id: string) => {
      setActiveId(id)
      setTilt({ x: 0, y: 0 })
      animate(600)
    },
    [animate],
  )

  const close = useCallback(
    (returnFocus: boolean) => {
      const id = activeId
      setActiveId(null)
      animate(600)
      if (returnFocus && id) {
        window.requestAnimationFrame(() => hotRefs.current[id]?.focus())
      }
    },
    [activeId, animate],
  )

  const step = useCallback(
    (d: number) => {
      const cur = parts.findIndex((p) => p.id === activeId)
      const next = parts[(cur + d + parts.length) % parts.length]
      if (next) open(next.id)
    },
    [parts, activeId, open],
  )

  const toggle = useCallback(
    (id: string) => {
      if (activeId === id) close(false)
      else open(id)
    },
    [activeId, close, open],
  )

  const switchVariant = (key: VariantKey) => {
    if (key === variant) return
    setActiveId(null)
    setVariant(key)
  }

  /** 聚焦时把热点推到说明卡对侧的留白区；未聚焦时只做轻微倾斜 */
  const planeTransform = useMemo(() => {
    if (active) {
      const aimX = active.x < 50 ? 36 : 64
      const lim = (K - 1) * 50
      const tx = clamp(aimX - 50 - K * (active.x - 50), -lim, lim)
      const ty = clamp(-K * (active.y - 50), -lim, lim)
      return `translate(${tx}%, ${ty}%) scale(${K})`
    }
    return `rotateX(${tilt.x}deg) rotateY(${tilt.y}deg)`
  }, [active, tilt])

  const onPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (active || animatingRef.current || reduced || e.pointerType === 'touch') return
    const r = e.currentTarget.getBoundingClientRect()
    const px = (e.clientY - r.top) / r.height - 0.5
    const py = (e.clientX - r.left) / r.width - 0.5
    const x = Math.round(-px * 2 * TILT_DEG * 10) / 10
    const y = Math.round(py * 2 * TILT_DEG * 10) / 10
    setTilt({ x, y })
  }

  const onPointerLeave = () => {
    if (active || animatingRef.current) return
    setTilt({ x: 0, y: 0 })
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Escape') {
      if (activeId) {
        e.preventDefault()
        close(true)
      }
    } else if (activeId && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
      e.preventDefault()
      step(e.key === 'ArrowLeft' ? -1 : 1)
    }
  }

  const k = active ? K : 1

  return (
    <Section id="hardware" tone="deep">
      <SectionHead eyebrow={HARDWARE.eyebrow} title={HARDWARE.title} lead={HARDWARE.lead} dark />

      {/* 整机组装演示：先看整机怎么装起来，再逐个部件拆开讲 */}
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

      <Reveal>
        <div className="mt-12 lg:mt-16" onKeyDown={onKeyDown}>
          <p className="mb-4 font-mono text-xs uppercase tracking-[0.16em] text-mist-soft">
            {HARDWARE.teardownLabel}
          </p>
          {/* 控制条：版本切换 + 部件清单 */}
          <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-center lg:gap-6">
            <div className="flex gap-2" role="group" aria-label="产品版本">
              {HARDWARE.variants.map((v) => {
                const on = v.key === variant
                return (
                  <button
                    key={v.key}
                    type="button"
                    aria-pressed={on}
                    onClick={() => switchVariant(v.key)}
                    className={`rounded-full border px-4 py-2 text-[13px] transition-colors ${
                      on
                        ? 'border-accent bg-accent font-semibold text-white'
                        : 'border-line-mid text-mist-mid hover:border-line-mid/80 hover:text-white'
                    }`}
                  >
                    {v.label}
                  </button>
                )
              })}
            </div>

            <div
              className="no-scrollbar flex gap-2 overflow-x-auto pb-1 lg:flex-wrap lg:overflow-visible lg:pb-0"
              role="group"
              aria-label="部件清单"
            >
              {parts.map((p) => {
                const on = p.id === activeId
                return (
                  <button
                    key={p.id}
                    type="button"
                    aria-pressed={on}
                    onClick={() => toggle(p.id)}
                    className={`inline-flex shrink-0 items-center gap-2 rounded-md border px-3 py-1.5 text-[13px] transition-colors ${
                      on
                        ? 'border-accent text-white'
                        : 'border-line-dark text-mist-mid hover:border-line-mid hover:text-white'
                    }`}
                  >
                    <span
                      className={`rounded-[3px] border px-1 font-mono text-[10.5px] font-bold tabular-nums ${
                        on
                          ? 'border-accent bg-accent text-white'
                          : 'border-line-mid text-mist-soft'
                      }`}
                    >
                      {p.no}
                    </span>
                    {p.name}
                  </button>
                )
              })}
            </div>
          </div>

          {/* 舞台 */}
          <div className="relative">
            <div
              onPointerMove={onPointerMove}
              onPointerLeave={onPointerLeave}
              onClick={(e) => {
                if (!(e.target as HTMLElement).closest('[data-hot]')) close(false)
              }}
              className={`relative overflow-hidden rounded-card border border-line-dark bg-graphite-900 [perspective:1400px] ${
                active ? 'cursor-zoom-out' : 'cursor-zoom-in'
              }`}
            >
              <div
                className="relative aspect-[1344/756] w-full [transform-style:preserve-3d] [will-change:transform]"
                style={{
                  transform: planeTransform,
                  transition: `transform ${duration}s cubic-bezier(.22,.61,.36,1)`,
                }}
              >
                {HARDWARE.variants.map((v) => (
                  <img
                    key={v.key}
                    src={v.image}
                    alt={`${v.label}爆炸图`}
                    loading="lazy"
                    draggable={false}
                    className={`pointer-events-none absolute inset-0 h-full w-full select-none object-cover transition-opacity duration-500 ${
                      v.key === variant ? 'opacity-100' : 'opacity-0'
                    }`}
                  />
                ))}

                {/* 聚焦遮罩：只留热点周围一圈可见 */}
                <div
                  aria-hidden="true"
                  className={`pointer-events-none absolute inset-0 transition-opacity duration-500 ${
                    active ? 'opacity-100' : 'opacity-0'
                  }`}
                  style={
                    active
                      ? {
                          background: `radial-gradient(circle at ${active.x}% ${active.y}%, rgba(6,12,24,0) 0, rgba(6,12,24,0) 9%, rgba(6,12,24,0.84) 22%)`,
                        }
                      : undefined
                  }
                />

                {/* 热点 */}
                <div className="pointer-events-none absolute inset-0 [transform-style:preserve-3d]">
                  {parts.map((p) => {
                    const on = p.id === activeId
                    return (
                      <button
                        key={p.id}
                        data-hot
                        ref={(el) => {
                          hotRefs.current[p.id] = el
                        }}
                        type="button"
                        aria-pressed={on}
                        aria-label={`${p.no} ${p.name}`}
                        onClick={() => toggle(p.id)}
                        style={{
                          left: `${p.x}%`,
                          top: `${p.y}%`,
                          transform: `translate(-50%, -50%) translateZ(36px) scale(${1 / k})`,
                        }}
                        className={`pointer-events-auto absolute grid h-9 w-9 place-items-center rounded-full border font-mono text-xs font-semibold tabular-nums leading-none transition-colors ${
                          on
                            ? 'border-accent bg-accent text-white'
                            : 'border-white/60 bg-graphite-950/80 text-white hover:border-accent hover:bg-graphite-950'
                        }`}
                      >
                        {p.no}
                        {!on && !reduced ? (
                          <span
                            aria-hidden="true"
                            className="absolute -inset-1.5 animate-ping rounded-full border border-accent-bright/60"
                          />
                        ) : null}
                      </button>
                    )
                  })}
                </div>
              </div>
            </div>

            {/* 说明卡：桌面端浮在图上，移动端落在图下方 */}
            {active ? (
              <div
                role="region"
                aria-live="polite"
                aria-label="部件说明"
                className={`mt-3 rounded-card border border-line-mid bg-graphite-900/95 p-5 shadow-[0_18px_50px_rgba(0,0,0,0.45)] lg:absolute lg:top-4 lg:mt-0 lg:w-[min(330px,36%)] ${
                  active.x >= 50 ? 'lg:left-4' : 'lg:right-4'
                }`}
              >
                <div className="flex items-start gap-3">
                  <span className="shrink-0 rounded bg-accent px-1.5 py-1 font-mono text-xs font-bold tabular-nums text-white">
                    {active.no}
                  </span>
                  <div className="min-w-0">
                    <h3 className="text-lg font-bold leading-tight tracking-tight text-white">
                      {active.name}
                    </h3>
                    <p className="mt-1 text-[11px] uppercase tracking-[0.1em] text-mist-soft">
                      {active.en}
                    </p>
                  </div>
                  <button
                    type="button"
                    aria-label="关闭说明"
                    onClick={() => close(true)}
                    className="ml-auto grid h-7 w-7 shrink-0 place-items-center rounded-md border border-line-mid text-mist-mid transition-colors hover:border-line-mid/80 hover:text-white"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>

                <p className="mt-3.5 text-sm font-semibold text-white">{active.role}</p>

                <ul className="mt-2.5">
                  {active.points.map((t) => (
                    <li
                      key={t}
                      className="border-t border-line-dark py-2 text-[13px] leading-relaxed text-mist-mid"
                    >
                      {t}
                    </li>
                  ))}
                </ul>

                <div className="mt-2 flex items-center justify-between gap-2 border-t border-line-dark pt-3">
                  <button
                    type="button"
                    onClick={() => step(-1)}
                    className="inline-flex items-center gap-1 rounded-md border border-line-mid px-2.5 py-1.5 text-[13px] text-mist-mid transition-colors hover:text-white"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                    上一处
                  </button>
                  <span className="font-mono text-xs tabular-nums text-mist-soft">
                    {activeIdx + 1} / {parts.length}
                  </span>
                  <button
                    type="button"
                    onClick={() => step(1)}
                    className="inline-flex items-center gap-1 rounded-md border border-line-mid px-2.5 py-1.5 text-[13px] text-mist-mid transition-colors hover:text-white"
                  >
                    下一处
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ) : null}
          </div>

          <p className="mt-4 text-[13px] text-mist-soft">
            点击热点或上方清单聚焦部件，←/→ 逐个浏览，Esc 或点击空白处复位。
          </p>
        </div>
      </Reveal>
    </Section>
  )
}

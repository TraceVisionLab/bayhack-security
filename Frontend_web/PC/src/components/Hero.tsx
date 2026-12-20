import { ArrowRight } from 'lucide-react'
import { HERO } from '../data/content'
import { ExternalEntry } from './ExternalEntry'
import { ShinyText } from './ShinyText'

/**
 * 01 HERO。
 * 结构对齐提示词：全屏循环视频背景 → 顶部两栏说明 → 居中眉标 + 两行超大标题 → 圆形 CTA。
 * 与提示词的唯一差异：CTA 用品牌蓝渐变而非纯黑——黑底视频上黑色按钮不可读。
 */
export function Hero() {
  return (
    <section id="top" className="relative h-screen min-h-[680px] w-full overflow-hidden bg-black">
      {/* 视频背景：autoplay / loop / muted / playsinline */}
      <video
        className="absolute inset-0 h-full w-full object-cover"
        src={HERO.videoUrl}
        autoPlay
        loop
        muted
        playsInline
        preload="auto"
        aria-hidden="true"
      />

      {/* 可读性遮罩：保证白字在任意视频帧上都达到对比度要求 */}
      <div
        aria-hidden="true"
        className="absolute inset-0 bg-gradient-to-b from-graphite-950/85 via-graphite-950/60 to-graphite-950/92"
      />
      <div
        aria-hidden="true"
        className="absolute inset-0 bg-[radial-gradient(ellipse_60%_50%_at_50%_45%,rgba(47,139,255,0.18),transparent_70%)]"
      />

      {/* 内容层 */}
      <div className="relative z-10 mx-auto flex h-full w-full max-w-7xl flex-col justify-between px-6 pb-10 pt-24 md:px-8 md:pb-14 md:pt-28 lg:pt-14">
        {/* 顶部两栏：左说明 / 右对齐数字句 */}
        <div className="grid gap-4 lg:grid-cols-2 lg:gap-12">
          <p className="max-w-xl text-balance text-sm leading-relaxed text-white/80 md:text-base">
            {HERO.leftNote}
          </p>
          <p className="text-sm leading-relaxed text-white/80 md:text-base lg:text-right">
            {HERO.rightNote}
          </p>
        </div>

        {/* 居中主标题 */}
        <div className="my-auto py-8 text-center">
          <p className="font-mono text-xs uppercase tracking-[0.18em] text-white/80 md:text-sm">
            {HERO.kicker}
          </p>

          <h1 className="mx-auto mt-5 max-w-5xl text-5xl font-medium leading-[0.85] tracking-tighter text-white sm:text-6xl md:text-7xl lg:text-8xl xl:text-9xl">
            <span className="block">{HERO.titleLine1}</span>
            <ShinyText className="mt-1 block">{HERO.titleLine2}</ShinyText>
          </h1>

          <div className="mt-9 flex flex-col items-center justify-center gap-3 sm:flex-row">
            <a
              href={HERO.ctaPrimary.href}
              className="group inline-flex items-center gap-2 rounded-full bg-gradient-to-r from-brand-deep to-brand-blue px-6 py-3 text-sm font-semibold text-white transition-opacity hover:opacity-90 md:px-8 md:py-4 md:text-base"
            >
              {HERO.ctaPrimary.label}
              <ArrowRight
                className="h-4 w-4 transition-transform duration-300 group-hover:translate-x-1"
                aria-hidden="true"
              />
            </a>
            <ExternalEntry variant="outline" />
          </div>
        </div>

        {/* 底部：英文标语 + 次级入口 */}
        <div className="flex flex-col items-center gap-3 border-t border-white/15 pt-5 sm:flex-row sm:justify-between">
          <p className="font-mono text-xs tracking-[0.08em] text-white/70 md:text-sm">{HERO.tagline}</p>
          <a
            href={HERO.ctaSecondary.href}
            className="text-sm text-white/80 underline-offset-4 transition-colors hover:text-white hover:underline"
          >
            {HERO.ctaSecondary.label} →
          </a>
        </div>
      </div>
    </section>
  )
}

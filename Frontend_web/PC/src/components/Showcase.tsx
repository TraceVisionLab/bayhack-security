import { HERO } from '../data/content'
import { Reveal } from './Reveal'

/**
 * 品牌与硬件亮相带。
 * 承接 Hero：一屏之内把「品牌墙 + 真实硬件」交代清楚，
 * 底色与 Hero 收尾同色，视觉上像 Hero 的延伸而非新章节。
 */
export function Showcase() {
  return (
    <section className="bg-graphite-950 pb-20 pt-4 md:pb-28">
      <div className="mx-auto w-full max-w-content px-6 md:px-8">
        <Reveal>
          <figure className="overflow-hidden rounded-card border border-line-dark bg-graphite-900 shadow-[0_24px_70px_rgba(0,0,0,0.5)]">
            <img
              src={HERO.hardwareImage}
              alt="TraceScope Vision 品牌墙与智能摄像头硬件"
              className="h-auto w-full"
              loading="lazy"
            />
          </figure>
        </Reveal>
      </div>
    </section>
  )
}

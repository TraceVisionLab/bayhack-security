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

        <Reveal delay={0.1}>
          <div className="mt-6 grid gap-4 sm:grid-cols-3">
            {[
              { k: '设备端推理', v: '人形检测、跟踪、关键帧提取都在板上完成' },
              { k: '只传事件', v: '上传筛选后的事件与片段，不传全部视频' },
              { k: '开箱即装', v: '墙面、货架立柱均可安装，一次标定长期有效' },
            ].map((item) => (
              <div key={item.k} className="border-t border-line-dark pt-4">
                <p className="text-sm font-semibold text-white">{item.k}</p>
                <p className="mt-1.5 text-sm leading-relaxed text-mist-mid">{item.v}</p>
              </div>
            ))}
          </div>
        </Reveal>
      </div>
    </section>
  )
}

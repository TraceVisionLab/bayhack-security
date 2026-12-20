import { ArrowUpRight } from 'lucide-react'
import { H5_ENTRY, H5_URL } from '../data/content'

type Variant = 'solid' | 'outline' | 'ghost'

interface ExternalEntryProps {
  /** solid：主操作（蓝渐变）；outline：深色面次级；ghost：浅色面文字链 */
  variant?: Variant
  label?: string
  className?: string
  /** 移动端撑满一行 */
  block?: boolean
}

const VARIANT_CLASS: Record<Variant, string> = {
  solid:
    'bg-gradient-to-r from-brand-deep to-brand-blue px-6 py-3 text-sm text-white hover:opacity-90 md:px-8 md:py-4 md:text-base',
  outline: 'border border-line-mid px-5 py-3 text-sm text-white hover:border-accent-bright',
  ghost: 'px-0 py-1 text-sm text-accent hover:opacity-80',
}

/**
 * H5 操作界面入口（全站统一出口）。
 * 一律新窗口打开并带 noopener/noreferrer，避免外链反向操控当前页。
 * 入口散落在导航、Hero、应用展示、愿景与页脚，文案与样式都从这里取，不各处硬写。
 */
export function ExternalEntry({
  variant = 'solid',
  label = H5_ENTRY.label,
  className = '',
  block = false,
}: ExternalEntryProps) {
  return (
    <a
      href={H5_URL}
      target="_blank"
      rel="noopener noreferrer"
      className={`group inline-flex items-center justify-center gap-1.5 rounded-full font-semibold transition-opacity ${VARIANT_CLASS[variant]} ${
        block ? 'w-full' : ''
      } ${className}`}
    >
      {label}
      <ArrowUpRight
        className="h-4 w-4 transition-transform duration-300 group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
        aria-hidden="true"
      />
      <span className="sr-only">（新窗口打开）</span>
    </a>
  )
}

import { useId } from 'react'

interface BrandMarkProps {
  className?: string
}

/**
 * 品牌标识（内联 SVG）。
 * 取景框四角 + 播放三角 + 轨道与光点，配色为品牌蓝渐变。
 * 用矢量而非位图：导航在深色底上，位图自带白底会露边。
 */
export function BrandMark({ className = 'h-8 w-8' }: BrandMarkProps) {
  const id = useId().replace(/:/g, '')
  const gid = `ts-mark-${id}`

  return (
    <svg viewBox="0 0 48 48" className={className} aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={gid} x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#1b4dff" />
          <stop offset="48%" stopColor="#2f8bff" />
          <stop offset="100%" stopColor="#35c8f5" />
        </linearGradient>
      </defs>

      {/* 取景框四角 */}
      <path
        d="M9 15v-4a2 2 0 0 1 2-2h4M33 9h4a2 2 0 0 1 2 2v4M39 33v4a2 2 0 0 1-2 2h-4M15 39h-4a2 2 0 0 1-2-2v-4"
        fill="none"
        stroke={`url(#${gid})`}
        strokeWidth="2.2"
        strokeLinecap="round"
      />

      {/* 轨道 */}
      <ellipse
        cx="24"
        cy="25"
        rx="17"
        ry="6"
        fill="none"
        stroke={`url(#${gid})`}
        strokeWidth="1.5"
        transform="rotate(-20 24 25)"
        opacity="0.9"
      />

      {/* 播放三角 */}
      <path
        d="M19.5 16.2v15.6a1.5 1.5 0 0 0 2.3 1.3l12.4-7.8a1.5 1.5 0 0 0 0-2.6L21.8 14.9a1.5 1.5 0 0 0-2.3 1.3Z"
        fill={`url(#${gid})`}
      />

      {/* 轨道光点 */}
      <circle cx="39.5" cy="19.5" r="2.1" fill="#35c8f5" />
    </svg>
  )
}

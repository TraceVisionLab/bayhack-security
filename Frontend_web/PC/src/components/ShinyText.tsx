import { animate, motion, useMotionTemplate, useMotionValue } from 'framer-motion'
import { useEffect, type ReactNode } from 'react'
import { useReducedMotion } from '../lib/useReducedMotion'

interface ShinyTextProps {
  children: ReactNode
  /** 底层渐变：默认取品牌蓝渐变（与 logo 同源） */
  baseGradient?: string
  /** 扫光高光色 */
  shineColor?: string
  /** 一轮扫光时长（秒） */
  speed?: number
  /** 扫光角度（度） */
  spread?: number
  className?: string
}

/**
 * 扫光渐变文字。
 * 双层背景：下层是品牌蓝渐变（静态），上层是白色高光带（仅此层位移）。
 * 上层放大到 3 倍，高光带位于图片中心；background-position 从 100% 移到 0% 时，
 * 可见窗口从图片右侧滑向左侧，视觉上等价于高光自左向右掠过文字。
 * 两端窗口内均无高光带，循环无跳变。reduced-motion 下只保留静态渐变。
 */
export function ShinyText({
  children,
  baseGradient = 'linear-gradient(100deg, #1b4dff 0%, #2f8bff 46%, #35c8f5 100%)',
  shineColor = '#ffffff',
  speed = 3,
  spread = 100,
  className = '',
}: ShinyTextProps) {
  const reduced = useReducedMotion()
  const pos = useMotionValue(100)

  useEffect(() => {
    if (reduced) return
    const controls = animate(pos, 0, { duration: speed, ease: 'linear', repeat: Infinity })
    return () => controls.stop()
  }, [pos, speed, reduced])

  const backgroundPosition = useMotionTemplate`${pos}% 0%, 0% 0%`

  const style = {
    backgroundImage: `linear-gradient(${spread}deg, transparent 42%, ${shineColor} 50%, transparent 58%), ${baseGradient}`,
    backgroundSize: '300% 100%, 100% 100%',
    backgroundRepeat: 'no-repeat, no-repeat',
    WebkitBackgroundClip: 'text',
    backgroundClip: 'text',
    WebkitTextFillColor: 'transparent',
    color: 'transparent',
  } as const

  return (
    <motion.span className={className} style={{ ...style, backgroundPosition }}>
      {children}
    </motion.span>
  )
}

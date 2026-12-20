import { motion } from 'framer-motion'
import type { ReactNode } from 'react'
import { useReducedMotion } from '../lib/useReducedMotion'

interface RevealProps {
  children: ReactNode
  /** 延迟（秒），用于同屏 stagger */
  delay?: number
  /** 起始位移（px） */
  y?: number
  className?: string
}

/** 入场动效统一出口：全站只用这一种进入方式，缓动与时长一致。 */
export function Reveal({ children, delay = 0, y = 16, className = '' }: RevealProps) {
  const reduced = useReducedMotion()

  if (reduced) {
    return <div className={className}>{children}</div>
  }

  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-80px' }}
      transition={{ duration: 0.6, delay, ease: [0.2, 0.8, 0.2, 1] }}
    >
      {children}
    </motion.div>
  )
}

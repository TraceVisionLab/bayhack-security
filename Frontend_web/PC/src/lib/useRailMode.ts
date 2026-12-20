import { useEffect, useState } from 'react'

/**
 * 导航模式：首屏用顶部导航，滚动超过阈值后切换为右侧侧边导航。
 * 两套导航共用这一个判定，避免各算各的导致切换不同步。
 */
export function useRailMode(threshold = 360): boolean {
  const [rail, setRail] = useState(false)

  useEffect(() => {
    const update = () => setRail(window.scrollY > threshold)
    update()
    window.addEventListener('scroll', update, { passive: true })
    window.addEventListener('resize', update)
    return () => {
      window.removeEventListener('scroll', update)
      window.removeEventListener('resize', update)
    }
  }, [threshold])

  return rail
}

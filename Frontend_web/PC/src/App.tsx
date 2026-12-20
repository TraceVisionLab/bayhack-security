import { BackToTop } from './components/BackToTop'
import { Brand } from './components/Brand'
import { Capability } from './components/Capability'
import { Footer } from './components/Footer'
import { Hardware } from './components/Hardware'
import { Hero } from './components/Hero'
import { Navbar } from './components/Navbar'
import { Product } from './components/Product'
import { Scenario } from './components/Scenario'
import { Shift } from './components/Shift'
import { Showcase } from './components/Showcase'
import { SideNav } from './components/SideNav'
import { Story } from './components/Story'
import { TeardownSection } from './components/TeardownSection'
import { Vision } from './components/Vision'
import { useRailMode } from './lib/useRailMode'

/**
 * 页面动线：情感钩子 → 品牌亮相 → 建立认同 → 讲清转折 → 展示硬件
 *          → 拆解讲解 → 展示能力 → 拿出证据 → 落到场景 → 升华愿景 → 品牌收口。
 * 深浅交替：Hero/Showcase(深) → Story(浅) → Shift(浅灰) → Hardware/Teardown(深)
 *          → Capability(浅) → Product(深) → Scenario(浅灰) → Vision(深) → Brand(浅)。
 *
 * 导航：首屏为顶部导航（Navbar），滚动超过阈值后切换为右侧 SideNav。
 *      首屏不预留右侧空白；侧边导航滑入时内容区才平滑左移让位。
 */
export default function App() {
  const rail = useRailMode()

  return (
    <>
      <Navbar />
      <SideNav />
      <div className="rail-shift" data-rail={rail}>
        <main>
          <Hero />
          <Showcase />
          <Story />
          <Shift />
          <Hardware />
          <TeardownSection />
          <Capability />
          <Product />
          <Scenario />
          <Vision />
          <Brand />
        </main>
        <Footer />
      </div>
      <BackToTop />
    </>
  )
}

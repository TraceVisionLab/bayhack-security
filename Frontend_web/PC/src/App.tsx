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

/**
 * 页面动线：情感钩子 → 品牌亮相 → 建立认同 → 讲清转折 → 展示硬件
 *          → 拆解讲解 → 展示能力 → 拿出证据 → 落到场景 → 升华愿景 → 品牌收口。
 * 深浅交替：Hero/Showcase(深) → Story(浅) → Shift(浅灰) → Hardware/Teardown(深)
 *          → Capability(浅) → Product(深) → Scenario(浅灰) → Vision(深) → Brand(浅)。
 *
 * 导航：桌面端为右侧固定 SideNav，内容区整体左移让位（lg:pr-52）；
 *      移动端为顶部 Navbar + 汉堡菜单。
 */
export default function App() {
  return (
    <>
      <Navbar />
      <SideNav />
      <div className="lg:pr-52">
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

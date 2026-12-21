/**
 * 全站内容单一事实源。
 * 视图层不写死文案——改文案只改这里，组件只负责渲染。
 */

/** H5 操作界面线上地址与入口文案（全站统一） */
export const H5_URL = import.meta.env.VITE_H5_URL || 'https://bayhack.linzlab.top/'

/** public/ 静态资产路径（适配 GitHub Pages 子路径部署） */
const asset = (path: string) => `${import.meta.env.BASE_URL}${path}`
export const H5_ENTRY = {
  label: '进入 H5 操作界面',
  shortLabel: '体验 H5 端',
} as const

/** 顶部导航 */
export const NAV_LINKS = [
  { label: '故事', href: '#story' },
  { label: '转折', href: '#shift' },
  { label: '硬件', href: '#hardware' },
  { label: '拆解', href: '#teardown' },
  { label: '能力', href: '#capability' },
  { label: '应用', href: '#product' },
  { label: '场景', href: '#scenario' },
  { label: '愿景', href: '#vision' },
] as const

/** 01 HERO —— 结构对齐 DesignPro 提示词：顶部两栏 → 居中大标题 → CTA */
export const HERO = {
  /** 视频背景（autoplay / loop / muted / inline） */
  videoUrl:
    'https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260328_105406_16f4600d-7a92-4292-b96e-b19156c7830a.mp4',
  leftNote:
    '从一间校园驿站出发，让 AI 成为人与现实世界之间的智能视觉入口。',
  rightNote: '一句话，找到你想找的。',
  kicker: 'TraceScope Vision · AI 视觉追溯平台',
  /** 大标题两行：第 1 行白色常规字重，第 2 行扫光渐变 */
  titleLine1: '让每一次寻找，',
  titleLine2: '都不再大海捞针。',
  tagline: 'Anything You Need to Find. Anywhere You Need to Look.',
  ctaPrimary: { label: '看它如何工作', href: '#product' },
  ctaSecondary: { label: '读我们的故事', href: '#story' },
  hardwareImage: asset('assets/hw-hero.png'),
} as const

/** 02 STORY —— 六章叙事弧（源自品牌文档） */
export const STORY = {
  eyebrow: 'Our Story',
  title: '从一件快递，到一个世界',
  lead: '六章故事，一条主线。每一拍只讲一件事——这是整页的叙事骨架，也是产品存在的理由。',
  beats: [
    {
      idx: 'CH.01',
      name: '一个驿站',
      text: '快递丢了，人工翻监控几十分钟。摄像头明明记录了，为什么寻找这么难？',
    },
    {
      idx: 'CH.02',
      name: '整个物流',
      text: '从一个驿站到一个中转中心，让货物流转更高效可溯。',
    },
    {
      idx: 'CH.03',
      name: '走向城市',
      text: '商场、医院、园区——海量视频，缺一个简单的检索方式。',
    },
    {
      idx: 'CH.04',
      name: '公共安全',
      text: '合法授权下，让线索更快被发现，辅助而非取代专业判断。',
    },
    {
      idx: 'CH.05',
      name: '走进家庭',
      text: '「我的手机在哪？」——以前的答案是找妈妈，未来是问 AI。',
    },
    {
      idx: 'CH.06',
      name: '最终愿景',
      text: '让世界留下的每一份视觉记录，都有机会成为答案的线索。',
    },
  ],
} as const

/** 03 SHIFT —— 转折对照 */
export const SHIFT = {
  eyebrow: 'The Shift',
  title: '过去，你需要知道摄像头在哪',
  lead: '全页的转折点。左边是所有人熟悉的流程，右边是产品真正改变的那一步。',
  before: {
    label: 'Before / 过去',
    title: '人去找视频',
    items: [
      { k: '定位', v: '先确认物品可能出现在哪个区域' },
      { k: '调取', v: '找到对应摄像头与时间段' },
      { k: '拖动', v: '反复拖动时间轴逐帧排查' },
      { k: '拼凑', v: '跨多个摄像头还原路径' },
    ],
  },
  after: {
    label: 'After / 现在',
    title: '视频来找人',
    items: [
      { k: '描述', v: '用一句话说出想找什么' },
      { k: '理解', v: 'AI 解析需求，调用视觉能力' },
      { k: '关联', v: '跨摄像头检索，定位关键帧' },
      { k: '还原', v: '整理出现位置与完整时间线' },
    ],
  },
} as const

/** 04 HARDWARE —— 部件讲解数据（坐标为图片百分比） */
export interface HwPart {
  id: string
  no: string
  name: string
  en: string
  /** 热点位置：图片宽高百分比 */
  x: number
  y: number
  role: string
  points: string[]
}

export const HARDWARE = {
  eyebrow: 'The Hardware',
  title: '为持续感知而生的智能终端',
  lead: '先看整机怎么装起来：感知在设备端完成，只把筛选后的事件回传。',
  /** 整机组装演示视频（10s 循环） */
  assembly: {
    src: asset('assets/hw-assembly.mp4'),
    poster: asset('assets/hw-assembly-poster.png'),
    label: 'Assembly · 整机组装',
    caption: '从主板、散热到外壳，10 秒看完一台设备如何装配成形',
    alt: '设备由内部主板、风扇与外壳逐步组装为整机的动态演示',
  },
  /** 硬件区块的三条关键事实 */
  specs: [
    { k: '设备端推理', v: '人形检测、跟踪、关键帧提取都在板上完成' },
    { k: '只传事件', v: '上传筛选后的事件与片段，不传全部视频' },
    { k: '开箱即装', v: '墙面、货架立柱均可安装，一次标定长期有效' },
  ],
  variants: [
    { key: 'orange', label: '橙色特别版', image: asset('assets/hw-exploded-orange.png') },
    { key: 'black', label: '经典黑色版', image: asset('assets/hw-exploded-black.png') },
  ] as const,
  parts: {
    orange: [
      {
        id: 'lens',
        no: '01',
        name: '镜头模组',
        en: 'Lens Module',
        x: 15.5,
        y: 50,
        role: '采集现场画面',
        points: [
          '画面在设备端直接进入人形检测与跟踪，不经过云端。',
          '门口判断进出、货架判断取放，都以这一路画面为准。',
          '橙色装饰环加蜂窝面板，外观更有辨识度。',
        ],
      },
      {
        id: 'arm',
        no: '02',
        name: '万向支架',
        en: 'Mount Arm',
        x: 28,
        y: 67,
        role: '固定取景角度',
        points: [
          '一次调好角度后锁紧，镜头不再移动。',
          '取景区域固定，标定结果才能长期有效。',
        ],
      },
      {
        id: 'front',
        no: '03',
        name: '前壳',
        en: 'Front Shell',
        x: 40,
        y: 64,
        role: '容纳主控板',
        points: ['正面指示灯显示运行状态。', '侧向开孔进风，接口集中在下方。'],
      },
      {
        id: 'board',
        no: '04',
        name: '主控板与散热',
        en: 'Mainboard & Cooling',
        x: 57,
        y: 55,
        role: '在设备端完成识别',
        points: [
          '人形检测、跟踪、进出判断和关键帧提取都在板上完成。',
          '只上传通过筛选的事件及其录像片段、关键帧，不是全部视频。',
          '散热风扇直接装在主控板上。',
        ],
      },
      {
        id: 'rear',
        no: '05',
        name: '后壳',
        en: 'Rear Shell',
        x: 75,
        y: 42,
        role: '保护主板',
        points: ['容纳主板后半部分，与底座贴合固定。'],
      },
      {
        id: 'mount',
        no: '06',
        name: '壁装底座',
        en: 'Wall Mount',
        x: 88,
        y: 32,
        role: '墙面、货架立柱都能装',
        points: ['设备整体挂在底座上。'],
      },
    ],
    black: [
      {
        id: 'lens',
        no: '01',
        name: '镜头模组',
        en: 'Lens Module',
        x: 16,
        y: 52,
        role: '采集现场画面',
        points: [
          '画面在设备端直接进入人形检测与跟踪，不经过云端。',
          '门口判断进出、货架判断取放，都以这一路画面为准。',
        ],
      },
      {
        id: 'arm',
        no: '02',
        name: '万向支架',
        en: 'Mount Arm',
        x: 27,
        y: 67,
        role: '固定取景角度',
        points: [
          '一次调好角度后锁紧，镜头不再移动。',
          '取景区域固定，标定结果才能长期有效。',
        ],
      },
      {
        id: 'front',
        no: '03',
        name: '前壳',
        en: 'Front Shell',
        x: 40,
        y: 64,
        role: '容纳主控板',
        points: ['正面指示灯显示运行状态。', '侧向开孔进风，接口集中在下方。'],
      },
      {
        id: 'board',
        no: '04',
        name: '主控板',
        en: 'Mainboard',
        x: 55,
        y: 55,
        role: '在设备端完成识别',
        points: [
          '人形检测、跟踪、进出判断和关键帧提取都在板上完成。',
          '只上传通过筛选的事件及其录像片段、关键帧，不是全部视频。',
        ],
      },
      {
        id: 'fan',
        no: '05',
        name: '散热风扇',
        en: 'Cooling Fan',
        x: 66,
        y: 48,
        role: '长时间推理保持稳定',
        points: ['持续带走主控板热量。'],
      },
      {
        id: 'rear',
        no: '06',
        name: '后壳',
        en: 'Rear Shell',
        x: 75,
        y: 42,
        role: '保护主板',
        points: ['容纳主板后半部分，与底座贴合固定。'],
      },
      {
        id: 'mount',
        no: '07',
        name: '壁装底座',
        en: 'Wall Mount',
        x: 88,
        y: 32,
        role: '墙面、货架立柱都能装',
        points: ['设备整体挂在底座上。'],
      },
    ],
  } as Record<'orange' | 'black', HwPart[]>,
} as const

/** 04b TEARDOWN —— 拆解讲解（独立区块） */
export const TEARDOWN = {
  eyebrow: 'Teardown',
  title: '拆开看，每个部件在做什么',
  lead: '两个版本共用同一套结构，差别在镜头模组与散热布局。点击热点或部件清单聚焦部件，逐个看它在整机里承担什么。',
  hint: '点击热点或上方清单聚焦部件，←/→ 逐个浏览，Esc 或点击空白处复位。',
} as const

/** 05 CAPABILITY —— Bento 网格 */
export const CAPABILITY = {
  eyebrow: 'What It Does',
  title: '五项能力，一条追溯链路',
  lead: '从一句话出发，到一条可核查的证据链结束。卡片大小即能力权重。',
  tiles: [
    {
      kind: 'stat',
      span: 2,
      dark: true,
      num: '自然语言',
      cap: '交互入口 · 一句话发起检索',
      title: '说一句话，就能开始寻找',
    },
    { kind: 'stat', span: 1, dark: false, num: '3D', cap: '数字孪生 · 现场还原', title: '空间轨迹可视' },
    { kind: 'stat', span: 1, dark: false, num: 'AI', cap: '人形与事件检索', title: '跨摄像头关联' },
    { kind: 'stat', span: 1, dark: false, num: '7×', cap: '关键帧证据链', title: '时间线还原' },
    {
      kind: 'text',
      span: 3,
      dark: false,
      title: '每一条结论都标注证据来源',
      text: '引用证据 7 项 · 分析于 12/19 23:35 · 结论需结合关键帧人工核查。AI 生成内容明确标注，不做黑箱判断。',
    },
  ],
} as const

/** 06 PRODUCT —— 真实应用界面（localhost:5173 运行中截图） */
export const PRODUCT = {
  eyebrow: 'See It In Action',
  title: '真实的界面，真实的追溯',
  lead: '以下均为 H5 应用运行中的真实截图，非渲染图。这是全页可信度的核心证据。',
  shots: [
    { src: asset('assets/app-device.png'), alt: '设备总览', cap: '01 · 设备总览 / 多画面预览' },
    { src: asset('assets/app-trace.png'), alt: 'AI 追溯结果', cap: '02 · AI 追溯 / 关键帧证据链' },
    { src: asset('assets/app-twin.png'), alt: '数字孪生', cap: '03 · 数字孪生 / 空间轨迹回放' },
    { src: asset('assets/app-events.png'), alt: '事件中心', cap: '04 · 事件中心 / 异常告警' },
  ],
} as const

/** 07 SCENARIO —— 落地场景 */
export const SCENARIO = {
  eyebrow: 'Where It Works',
  title: '一个能力，多种空间',
  lead: '从故事链的六章收敛到四类落地场景，形成「愿景 → 现实」的落点。',
  scenes: [
    { icon: 'package', name: '物流与仓储', text: '错放、漏分、误拿快速定位，货物流转全程可溯。' },
    { icon: 'building', name: '园区与场馆', text: '遗失物品、异常事件，跨区域视频线索一键关联。' },
    { icon: 'hospital', name: '医疗与商业', text: '设备最后出现位置、顾客遗失物，自然语言即可检索。' },
    { icon: 'home', name: '公共安全与家庭', text: '授权前提下辅助线索发现；走进日常，找回遗忘的小物件。' },
  ],
  disclaimer:
    '公共安全场景建立在严格权限管理、隐私保护与人工核验之上，技术辅助而不取代专业判断。',
} as const

/** 08 VISION —— 愿景收尾 */
export const VISION = {
  lines: ['让世界留下的每一份视觉记录，', '都有机会成为找到答案的线索。'],
  tagline: 'ANYTHING YOU NEED TO FIND. ANYWHERE YOU NEED TO LOOK.',
} as const

/** 09 BRAND —— 品牌资产与配色样板 */
export const BRAND = {
  eyebrow: 'Identity & Color',
  title: 'TraceScope Vision 品牌系统',
  lead: '视觉纪律：主题只有黑与蓝。石墨黑为底（取自暗场与黑色哑光硬件），混凝土灰做浅色章节（取自墙面），重点色统一走蓝色系——深蓝做主操作，亮蓝用于深色面，青蓝做高光与数字。不做大面积蓝紫渐变。',
  swatches: [
    { name: 'Graphite 950', hex: '#0A0B0D', use: '最深背景', chip: '#0a0b0d' },
    { name: 'Graphite 900', hex: '#101214', use: '深色章节', chip: '#101214' },
    { name: 'Graphite 800', hex: '#1B1F24', use: '深色卡片', chip: '#1b1f24' },
    { name: 'Accent Deep', hex: '#1B4DFF', use: '主操作 / 浅底重点', chip: '#1b4dff' },
    { name: 'Accent Bright', hex: '#2F8BFF', use: '深底重点', chip: '#2f8bff' },
    { name: 'Accent Cyan', hex: '#35C8F5', use: '高光 / 数字', chip: '#35c8f5' },
    { name: 'Concrete', hex: '#F3F4F5', use: '浅色章节', chip: '#f3f4f5' },
  ],
  assets: [
    { src: asset('assets/brand-logo.png'), alt: '品牌主标识', dark: true },
    { src: asset('assets/brand-lockup.png'), alt: '品牌横版组合', dark: false },
    { src: asset('assets/brand-variants.png'), alt: '品牌变体', dark: false, full: true },
  ],
} as const

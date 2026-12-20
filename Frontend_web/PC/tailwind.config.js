/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        /* 石墨黑体系：取自品牌图的仓库暗部与黑色哑光硬件 */
        graphite: {
          950: '#0a0b0d',
          900: '#101214',
          850: '#15181c',
          800: '#1b1f24',
          700: '#262b32',
          600: '#343a43',
        },
        /* 混凝土灰：取自品牌图墙面，用于浅色章节 */
        concrete: { DEFAULT: '#f3f4f5', dim: '#e8eaed' },
        /* 品牌蓝渐变的三段色：仅用于标识、扫光标题等品牌时刻 */
        brand: { deep: '#1b4dff', blue: '#2f8bff', cyan: '#35c8f5' },
        /* 重点色：统一走蓝色系，按语境分三层——深蓝做主操作，亮蓝用于深色面，青蓝做高光 */
        accent: {
          DEFAULT: '#1b4dff',
          bright: '#2f8bff',
          cyan: '#35c8f5',
          soft: '#e6f0ff',
        },
        ink: { DEFAULT: '#12151a', mid: '#4b5158', soft: '#868d96' },
        /* 深色面上的文字阶梯 */
        mist: { DEFAULT: '#f5f6f7', mid: '#b9bfc7', soft: '#868d96' },
        /* 发丝边框 */
        line: { light: '#dcdee2', dark: '#23272d', mid: '#30353d' },
      },
      fontFamily: {
        sans: [
          '"Space Grotesk Variable"', '"Noto Sans SC"', '"Source Han Sans CN"',
          'PingFang SC', 'Microsoft YaHei', 'sans-serif',
        ],
        mono: ['"JetBrains Mono Variable"', 'Consolas', 'monospace'],
      },
      maxWidth: { content: '1120px' },
      borderRadius: { card: '12px' },
      transitionTimingFunction: {
        enter: 'cubic-bezier(.2,.8,.2,1)',
      },
    },
  },
  plugins: [],
}

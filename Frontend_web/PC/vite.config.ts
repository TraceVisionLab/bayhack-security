import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  // GitHub Pages 子路径部署时由 CI 注入 VITE_BASE_PATH（如 /bayhack-security/）
  base: process.env.VITE_BASE_PATH || '/',
  plugins: [react()],
  server: { port: 5174, host: '127.0.0.1' },
})

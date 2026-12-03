import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 前后端分离：开发期把 /api 代理到后端（8100），前端自身 5173。
// 生产可改为 VITE_API_BASE 指向真实后端域名。
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8100',
        changeOrigin: true,
      },
    },
  },
})

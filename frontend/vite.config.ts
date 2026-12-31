import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 前后端分离：开发期把 /api 代理到后端（8100），前端自身 5173。
// 生产可改为 VITE_API_BASE 指向真实后端域名。
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '^/__board/api/': {
        target: 'http://127.0.0.1:18109',
        rewrite: path => path.slice('/__board'.length),
        bypass(req, res) {
          const referer = req.headers.referer
          const url = referer && URL.canParse(referer) ? new URL(referer) : null
          if (req.headers.host !== '127.0.0.1:5173' || url?.origin !== 'http://127.0.0.1:5173' ||
              url.searchParams.get('mock') !== '0' || url.searchParams.get('maic') !== 'local' ||
              !['focus', 'teaching', 'board'].every(key => url.searchParams.get(key) === '1')) {
            if (res) res.statusCode = 404
            return false
          }
          const cookie = req.headers.cookie?.split(/;\s*/).find(pair => pair.startsWith('ait_board_session='))
          delete req.headers.cookie
          delete req.headers.authorization
          if (cookie) req.headers.cookie = cookie.replace(/^ait_board_session=/, 'ait_session=')
        },
        configure(proxy) {
          proxy.on('proxyRes', response => {
            const cookies = response.headers['set-cookie']
            if (cookies) response.headers['set-cookie'] = cookies.filter(c => c.startsWith('ait_session='))
              .map(c => c.replace(/^ait_session=/, 'ait_board_session=').replace(/Path=\/(?=;|$)/i, 'Path=/__board'))
          })
        },
      },
      '/api': {
        target: 'http://127.0.0.1:8100',
        changeOrigin: true,
      },
    },
  },
})

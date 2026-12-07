import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ command }) => {
  const django = { target: process.env.CALIBRE_API_ORIGIN || 'http://127.0.0.1:8000', changeOrigin: false }
  return {
    plugins: [react()],
    base: command === 'build' ? '/static/ui/' : '/',
    server: {
      host: '127.0.0.1',
      strictPort: true,
      proxy: { '/api/': django, '/admin/': django, '/static/': django },
    },
  }
})

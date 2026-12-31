import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 빌드 결과는 Python 서버가 그대로 내보낸다. 개발할 때는 API만 8787로 넘긴다.
export default defineConfig({
  plugins: [react()],
  build: { outDir: '../engine/src/thinklayer/web', emptyOutDir: true },
  server: { host: '127.0.0.1', proxy: { '/api': { target: 'http://127.0.0.1:8787', headers: { origin: 'http://127.0.0.1:8787' }, changeOrigin: true } } },
})

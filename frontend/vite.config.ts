import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

// API(uvicorn, 127.0.0.1:8000)는 CORS가 없으므로 개발 서버가 /api를 넘겨준다
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
  // ponytail: echarts 전체를 묶어 청크가 크다(로컬 도구라 허용). 줄이려면 echarts/core 모듈 import
  build: { chunkSizeWarningLimit: 2000 },
  test: { environment: 'node' },
})

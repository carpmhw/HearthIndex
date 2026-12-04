import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

// 開發時把 /api 轉給本機 FastAPI；正式環境由 FastAPI 直接提供建置後的檔案，不需要代理。
export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  test: {
    include: ['src/**/*.test.ts'],
  },
})

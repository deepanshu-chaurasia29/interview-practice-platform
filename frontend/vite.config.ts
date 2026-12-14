import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const apiOrigin = process.env.PREPBIT_DEV_PROXY_TARGET

export default defineConfig({
  cacheDir: process.env.PREPBIT_VITE_CACHE_DIR,
  plugins: [react()],
  server: apiOrigin ? {
    proxy: { '/api/v1': { target: apiOrigin, changeOrigin: true } },
  } : undefined,
})


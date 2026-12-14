import tailwind from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig(({ mode }) => ({
  // Isolate the fixture build cache when the developer workspace is also running.
  cacheDir: mode === 'e2e' ? 'node_modules/.vite-e2e' : 'node_modules/.vite',
  plugins: [react(), tailwind()],
  server: { proxy: { '/api': process.env.DEV_API_TARGET || 'http://127.0.0.1:8000' } },
}))

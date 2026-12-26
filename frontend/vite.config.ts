import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5180,
    strictPort: true,
    // Same-origin API access, so the backend needs no CORS rules.
    proxy: { '/api': { target: 'http://127.0.0.1:8010', changeOrigin: true } },
  },
})

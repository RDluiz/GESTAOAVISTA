import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'

// Versão do build (lida do package.json) — vai para os tickets de erro
// (window.__APP_VERSION__, usado por utils/errorReporter.js)
const pkg = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf-8'))

export default defineConfig({
  plugins: [react()],
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version || 'dev'),
  },
  server: {
    port: 5174,
    allowedHosts: 'all',
    proxy: {
      '/api': {
        // 07/12/2026 (Fase 3B, item e): a API escuta só em 127.0.0.1;
        // "localhost" pode resolver para ::1 (IPv6) e o proxy não chegar.
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      }
    }
  }
})

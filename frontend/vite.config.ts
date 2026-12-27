import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

const file = (path: string) => fileURLToPath(new URL(path, import.meta.url))

/** The same addresses as in backend/app/api/pages.py, for the dev server. */
const appPages: Plugin = {
  name: 'app-pages',
  configureServer(server) {
    server.middlewares.use((req, _res, next) => {
      if (/^\/(home|connect|chat|login|orders|profile|group)(\?|$)/.test(req.url ?? '')) req.url = '/app.html'
      next()
    })
  },
}

export default defineConfig({
  plugins: [react(), tailwindcss(), appPages],
  resolve: { alias: { '@': file('./src') } },
  // Two pages, so the landing page does not load the chat, and the other way round.
  build: { rollupOptions: { input: { index: file('./index.html'), app: file('./app.html') } } },
  server: { proxy: { '/api': 'http://localhost:8000' } },
})

import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'

// In development the console runs on Vite and the data comes from
// scripts/serve.py; in production serve.py serves the built files itself.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: { '/api': 'http://127.0.0.1:8000', '/reports': 'http://127.0.0.1:8000' },
  },
  build: { chunkSizeWarningLimit: 1600 },
})

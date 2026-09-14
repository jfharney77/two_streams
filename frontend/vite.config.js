import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/chat': 'http://localhost:8001',
      '/health': 'http://localhost:8001',
      '/stats': 'http://localhost:8001',
      '/models': 'http://localhost:8001',
      '/runs': 'http://localhost:8001',
    },
  },
})

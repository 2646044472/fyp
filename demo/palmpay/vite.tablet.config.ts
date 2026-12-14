import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'

// This LAN-only build must never include the original merchant or wallet PWA.
export default defineConfig({
  plugins: [react(), tailwind()],
  build: { outDir: 'dist-tablet', rollupOptions: { input: 'tablet.html' } },
})

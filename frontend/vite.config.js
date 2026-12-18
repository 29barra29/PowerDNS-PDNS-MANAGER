import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://localhost:5380',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    // Seit Vite 8.4 (rolldown 1.5) liegen React/react-dom im Einstiegs-Chunk (~560 kB, gzip ~180 kB);
    // vorher als eigener, ohnehin vorgeladener Chunk. Kein Mehrgewicht, nur die Warnschwelle angepasst.
    chunkSizeWarningLimit: 700,
  },
})

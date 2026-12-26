import { fileURLToPath, URL } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  base: '/admin/',
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  define: {
    __APP_VERSION__: JSON.stringify('0.2.0'),
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8654',
        changeOrigin: false,
      },
    },
  },
  build: {
    outDir: '../../server/dataroost/web/admin',
    emptyOutDir: true,
    target: 'es2018',
    sourcemap: false,
    cssCodeSplit: true,
    chunkSizeWarningLimit: 1600,
  },
})

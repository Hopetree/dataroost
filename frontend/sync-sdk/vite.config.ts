import { defineConfig } from 'vite'

export default defineConfig({
  define: {
    __SDK_VERSION__: JSON.stringify('0.1.0'),
  },
  build: {
    outDir: '../../server/dataroost/web/sdk',
    emptyOutDir: true,
    target: 'es2018',
    sourcemap: false,
    minify: false,
    lib: {
      entry: 'src/index.ts',
      name: 'Dataroost',
      formats: ['es', 'iife'],
      fileName: (format) => (format === 'es' ? 'dataroost-sync.esm.js' : 'dataroost-sync.iife.js'),
    },
    rollupOptions: {
      output: {
        exports: 'named',
        extend: false,
      },
    },
  },
})

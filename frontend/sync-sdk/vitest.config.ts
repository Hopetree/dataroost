import { defineConfig } from 'vitest/config'

export default defineConfig({
  define: {
    __SDK_VERSION__: JSON.stringify('0.1.1'),
  },
  test: {
    environment: 'node',
    globals: true,
    include: ['tests/**/*.spec.ts'],
    testTimeout: 20000,
  },
})

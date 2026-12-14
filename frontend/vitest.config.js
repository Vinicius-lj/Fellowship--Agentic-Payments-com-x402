import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    include: ['test/**/*.test.js'],
    environment: 'jsdom',
    // Mesma origem do site local (é a URL de retorno cadastrada no Cognito).
    environmentOptions: { jsdom: { url: 'http://localhost:5173/' } },
    coverage: {
      provider: 'v8',
      include: ['*.js'],
      exclude: ['*.config.js'],
      reporter: ['text'],
      thresholds: { lines: 80, functions: 80, branches: 80, statements: 80 },
    },
  },
});

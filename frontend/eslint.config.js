// @ts-check
import eslint from '@eslint/js';
import prettier from 'eslint-config-prettier';
import globals from 'globals';

export default [
  { ignores: ['coverage/**', 'node_modules/**'] },
  eslint.configs.recommended,
  {
    // O site: scripts clássicos servidos pelo `python -m http.server`, sem bundler.
    files: ['*.js'],
    ignores: ['*.config.js'],
    languageOptions: {
      sourceType: 'script',
      globals: { ...globals.browser },
    },
    rules: {
      // Nada de HTML vindo de dados: só textContent (defesa contra XSS).
      'no-restricted-properties': [
        'error',
        { property: 'innerHTML', message: 'Use textContent/elementos.' },
        { property: 'outerHTML', message: 'Use textContent/elementos.' },
        { property: 'insertAdjacentHTML', message: 'Use textContent/elementos.' },
      ],
      'no-restricted-globals': ['error', { name: 'eval', message: 'Sem eval no site.' }],
      eqeqeq: 'error',
      'prefer-const': 'error',
      'no-var': 'error',
    },
  },
  {
    files: ['*.config.js', 'test/**/*.js'],
    languageOptions: {
      sourceType: 'module',
      globals: { ...globals.node, ...globals.browser },
    },
  },
  prettier,
];

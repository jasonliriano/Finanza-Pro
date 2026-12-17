/**
 * Fase 23 (P4) — ESLint mínimo: solo reglas de hooks de React.
 *
 * El tipado estricto ya lo cubre tsconfig (noUnusedLocals, strict); aquí
 * añadimos exclusivamente react-hooks para cazar bugs de dependencias y
 * reglas de hooks. Sin reglas de estilo: Tailwind + revisión manual bastan.
 */
import reactHooks from 'eslint-plugin-react-hooks'
import tsParser from '@typescript-eslint/parser'

export default [
  { ignores: ['dist/**', 'node_modules/**'] },
  {
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: {
      parser: tsParser,
      parserOptions: {
        ecmaVersion: 'latest',
        sourceType: 'module',
        ecmaFeatures: { jsx: true },
      },
    },
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
    },
  },
]
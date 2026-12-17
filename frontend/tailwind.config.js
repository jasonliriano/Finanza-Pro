/** Paleta fija del proyecto (docs/DEVELOPMENT_PROGRESS.md → Frontend/UI). */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        navy: '#10243A',
        brand: '#2563EB',
        mint: '#10B981',
        paper: '#F5F7FA',
        ink: '#1E293B',
        slate2: '#64748B',
        danger: '#DC2626',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'Segoe UI', 'Roboto', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [],
}
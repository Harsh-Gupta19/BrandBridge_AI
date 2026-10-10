// Tailwind runs as a PostCSS plugin so it also processes SCSS: Vite compiles each .scss file with
// Sass first, then hands the CSS to PostCSS, where `@apply` and theme tokens are resolved.
export default {
  plugins: {
    "@tailwindcss/postcss": {},
  },
};

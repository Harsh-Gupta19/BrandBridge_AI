# Frontend

Follow the frontend rules in @AGENTS.md (they also apply to every other AI assistant), and the
repository rules in @../AGENTS.md.

In short: no Tailwind strings in JSX — named classes in the component's `.module.scss` (with
`@apply` and theme tokens), shared ones in `src/common.module.scss`, combined with
`mergeClassProp`; every string from `src/i18n/en.ts`; check both light and dark themes.

# Frontend rules for AI coding assistants

These rules apply to any code generated in `frontend/` by Claude, GPT/Codex, Copilot or any other LLM.
They extend the repo-wide rules in `../AGENTS.md`. Read `src/README.md` for the folder layout.

Stack: React 18 + TypeScript, Vite, React Router 6 (data router), Tailwind CSS v4, shadcn/ui (Radix),
lucide-react, react-hook-form + zod, zustand, TanStack Query, axios, MSW.

## Rule 1: every page has its own SCSS module

- Each page file `XPage.tsx` has a co-located `XPage.module.scss` in the same folder.
- Import it as `import styles from "./XPage.module.scss";` (last import, after a blank line).
- Put `styles.root` on the page's outermost element, merged with Tailwind classes via `cn`:
  `className={cn(styles.root, "grid gap-6")}`.
- The SCSS file is only for what Tailwind utilities can't express cleanly: complex selectors,
  keyframes, `grid-template-areas`, third-party overrides. Do not use `@apply` in SCSS.
- Never create global class names. Global CSS lives only in `src/styles.css` (theme tokens).

```scss
// CampaignsPage.module.scss
.root {
  color: var(--foreground);
}

.board {
  grid-template-areas: "filters list" "filters detail";
}
```

## Rule 2: use shadcn/ui components and Tailwind classes, not custom classes

- Build UI from `@/components/ui/*` (Button, Card, Input, Field, Badge, Dialog, Table, Tabs,
  Select, Skeleton, Spinner…) and Tailwind utility classes.
- Need a component that isn't there? Add it with `npx shadcn@latest add <name>`. Do not hand-write
  an equivalent.
- Do not edit files in `src/components/ui/` for one page's needs. Pass `className` instead.
- Style links that look like buttons with `buttonVariants(...)` or `<Button asChild>`.
- Merge classes with `cn()` from `@/lib/utils`. No string concatenation for class names.
- No inline `style={{...}}` for colour, spacing or typography.

## Rule 3: colours and text only from theme tokens

Light and dark themes are switched by the tokens in `src/styles.css` (`:root` and `.dark`).
Using tokens is what makes dark mode work for free.

| Use                    | Tailwind class                                                   | In SCSS                                 |
| ---------------------- | ---------------------------------------------------------------- | --------------------------------------- |
| Page background / text | `bg-background` `text-foreground`                                | `var(--background)` `var(--foreground)` |
| Card surface           | `bg-card` `text-card-foreground`                                 | `var(--card)`                           |
| Primary action         | `bg-primary` `text-primary-foreground`                           | `var(--primary)`                        |
| Secondary / subtle     | `bg-secondary` `bg-muted` `bg-accent`                            | `var(--muted)`                          |
| Secondary text         | `text-muted-foreground`                                          | `var(--muted-foreground)`               |
| Errors / destructive   | `text-destructive` `bg-destructive/10`                           | `var(--destructive)`                    |
| Borders / focus        | `border` `border-input` `ring-ring`                              | `var(--border)` `var(--ring)`           |
| Radius                 | `rounded-lg` `rounded-xl`                                        | `var(--radius)`                         |
| Headings font          | `font-heading`                                                   | `var(--font-heading)`                   |
| Positive / creator     | `text-success` `bg-success`                                      | `var(--success)`                        |
| Medium / caution       | `text-warning` `bg-warning`                                      | `var(--warning)`                        |
| Always-dark brand area | `bg-panel` `text-panel-foreground` `text-panel-muted-foreground` | `var(--panel)`                          |

- Never write hex, `rgb()`, `oklch()` or named colours in components or SCSS.
- Never use Tailwind palette colours (`bg-blue-500`, `text-gray-600`). Use the tokens above.
- Need a new brand colour (e.g. for a status)? Add a token to `:root` **and** `.dark` in
  `src/styles.css`, map it in `@theme inline`, then use it.

## Rule 4: icons come from lucide-react

- Import from `lucide-react`: `import { Megaphone } from "lucide-react";`.
- No other icon libraries, no inline SVG icons, no emoji as icons.
- One exception: platform logos (Instagram, YouTube, Bluesky). lucide has no brand icons, so render
  them only through `<PlatformIcon platform=… />` in `src/components/PlatformIcon.tsx`, which wraps
  `@icons-pack/react-simple-icons` and colours them with the `--instagram` / `--youtube` / `--bluesky` tokens.
- Icon-only buttons need an `aria-label`. Decorative icons get `aria-hidden`.
- Inside shadcn `Button` the icon is auto-sized. Elsewhere use `size-4` / `size-5`.

## Rule 5: every user-facing string comes from `src/i18n/en.ts`

- No hardcoded text in JSX, `aria-label`, `placeholder`, zod messages or toasts. Add a key to
  `en.ts` (grouped by section: `auth.login.title`, `pages.campaigns.title`…) and read it with `trans`.
- Import from the index: `import { trans, Trans } from "@/i18n";`. Keys are type-checked.

```tsx
trans("auth.login.title"); // "Welcome back"
trans("auth.validation.passwordTooShort", { min: 8 }); // "$min" -> "Use at least 8 characters"
trans("greeting", { user: "Priya" }); // "Hi, I am <user/>" or "<user></user>" -> "Hi, I am Priya"

// A tag that must render an element (link, bold…) needs the component:
<Trans
  k="auth.login.noAccount" // "New to BrandBridge? <link>Create an account</link>"
  values={{ link: (text) => <Link to={paths.register}>{text}</Link> }}
/>;
```

- Build zod schemas inside a function (`createLoginSchema()`) called with `useMemo`, so messages use
  the active language.
- Data from the API (names, numbers) is not copy. Don't put it in `en.ts`.

## Pages, routing and navigation

- Pages live under `src/pages/<section>/`. Dashboard pages go in `src/pages/dashboard/<section>/`.
- Every page file ends with `export { XPage as Component };` so the router can lazy-load it.
- Register a route in `src/app/navigation.tsx` as `{ path: "x", lazy: () => import("@/pages/…/XPage") }`.
- Every URL comes from `src/app/paths.ts`. Never hardcode a URL string in a page.
- Navigate in code with the shared hook. Never call `useNavigate` directly in pages:

```tsx
const { navigateTo, goBack } = useAppNavigate();
navigateTo(paths.dashboard.campaignDetail(id));
navigateTo(paths.login, { replace: true });
```

- In JSX, use `<Link to={paths...}>` for normal links.

## API calls, loading and errors

- Endpoints are relative to `/api/v1` (the axios `baseURL` adds it). Put calls for an area in
  `src/services/<area>Service.ts`, e.g. `authService.login(signal, body)`.
- Until the backend implements an endpoint, add an MSW handler in `src/mocks/handlers.ts`.
  Mocks run in `npm run dev` only when `VITE_API_MOCKS=true`; by default the app calls the real backend.
- All HTTP goes through the shared axios instance `api` in `src/services/apiClient.ts`.
  Never call `fetch` or `axios` directly in a component.
- Use `useApi` for requests a page triggers (load on mount, submit a form, approve a proposal):

```tsx
const campaigns = useApi((signal) => api.get<Campaign[]>("/campaigns", { signal }), {
  immediate: true,
});

const createCampaign = useApi(
  (signal, body: CampaignInput) => api.post<Campaign>("/campaigns", body, { signal }),
  { onSuccess: (c) => navigateTo(paths.dashboard.campaignDetail(c.id)) },
);

if (campaigns.isLoading) return <PageLoader />;
if (campaigns.error)
  return <ErrorScreen error={campaigns.error} onRetry={() => campaigns.execute()} />;
```

- Always pass the `signal` through so requests are cancelled on unmount.
- Loading: `<PageLoader />` for a whole section, `<Skeleton />` for card/table placeholders,
  `<Spinner />` inside buttons while submitting. Route changes already show `NavigationLoader`.
- Errors: render `<ErrorScreen error={...} />`. It accepts axios errors, `AppError` from `useApi`,
  route errors and plain `Error`s. Do not build one-off error UIs.
- Field-level validation errors from forms show inline via shadcn `Field`, not `ErrorScreen`.

## Forms

- react-hook-form + zod + `zodResolver`. Define the zod schema first and infer the type from it.
- Render inputs with shadcn `Field` / `FieldLabel`, wired with `Controller`. Show field errors with
  `<FormError id message />` and point the input's `aria-describedby` at that `id`.
- React 18: shadcn components don't forward refs, so **don't spread `{...field}`** (it carries `ref`).
  Pass `name`, `value`, `onChange`, `onBlur` explicitly, and call
  `focusFirstInvalid(formRef.current)` as the `handleSubmit` error callback.
- Show API errors from `useApi` above the submit button with `<Alert variant="destructive">`.
- Disable the submit button and show `<Spinner />` while the request is in flight.

## Shared vs page-specific code

- `src/components/` is only for components used by two or more sections.
- Something used by one section lives next to its page in that section's folder.
- Hooks shared across sections go in `src/hooks/`. Types matching backend schemas go in `src/types/`.

## Before finishing

Run `npm run lint`, `npm test` and `npm run build`. All three must pass with zero warnings.

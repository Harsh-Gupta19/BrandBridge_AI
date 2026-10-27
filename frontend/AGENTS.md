# Frontend rules for AI coding assistants

These rules apply to any code generated in `frontend/` by Claude, GPT/Codex, Copilot or any other LLM.
They extend the repo-wide rules in `../AGENTS.md`. Read `src/README.md` for the folder layout.

Stack: React 18 + TypeScript, Vite, React Router 6 (data router), Tailwind CSS v4 (via PostCSS) with
SCSS modules, shadcn/ui (Radix), lucide-react, next-themes, react-hook-form + zod, zustand,
TanStack Query, axios, MSW.

## Rule 1: styles live in SCSS modules with meaningful class names

No Tailwind utility strings in JSX. Every element's look is a named class in a `.module.scss` file,
so the class name says what the element is (`styles.bundlePrice`, `styles.checklistRow`) and the
SCSS says how it looks.

- Every component or page `X.tsx` that styles anything has a co-located `X.module.scss`. Import it
  as `import styles from "./X.module.scss";` (last import, after a blank line). Components that
  share a structure may share one module (e.g. `AuthInput.module.scss`, `SetupCard.module.scss`).
- Pages put `styles.root` on their outermost element (`.root` includes `@apply text-foreground`).
- Inside a class, use the theme's utilities with `@apply` (Tailwind runs in PostCSS and every SCSS
  file gets `@reference "src/styles.css"` automatically, see `vite.config.ts`):

```scss
// RatesAvailabilityPage.module.scss
// One bundle: on/off, name and contents, price, saving and edit / remove.
.bundle {
  @apply flex flex-wrap items-center gap-3 rounded-lg border p-3;
}

.bundlePrice {
  @apply font-heading font-semibold tabular-nums;
}
```

- Name classes after what the element is, in camelCase: `header`, `summary`, `statusLine`,
  `bundlePrice`. State and variant classes extend the base name: `step` + `stepDone`,
  `pill` + `pillCurrent`. Never name a class after its looks (`flexRow`, `grayText`).
- Write a one-line comment above each class (or group) saying what it is on screen.
- Group related rules with `// ---- Section ----` dividers in larger modules.
- Do not edit `src/components/ui/` (shadcn). Style a shadcn component by passing a module class
  in `className`.
- Radix triggers (`DropdownMenuTrigger`, `PopoverTrigger`…) must not wrap `<Button>` with `asChild`:
  shadcn's Button doesn't forward refs on React 18, so the menu can't be positioned. Style the
  trigger itself: `className={mergeClassProp(buttonVariants({ variant: "ghost" }), styles.trigger)}`.

## Rule 2: shared patterns go in `src/common.module.scss`; combine classes with `mergeClassProp`

- `src/common.module.scss` holds patterns used by two or more pages: page header (`pageHeader`,
  `pageEyebrow`, `pageTitle`), text (`hint`, `mutedText`, `eyebrow`, `link`, `cardTitle`), icons
  (`icon`, `iconMuted`, `iconSuccess`…), badges (`badgeSuccess`, `badgeWarning`), card spacing
  (`cardRoomy`, `cardCompact`), layout (`stack*`, `row`, `rowWrap`, `rowBetween`, `textColumn`),
  chips, switches and motion (`reveal`, `spin`, `pulse`). Read it before writing a new class.
- Add a class to `common.module.scss` only when a second page needs it; otherwise keep it in the
  page's module. Import it as `import common from "@/common.module.scss";`.
- Combine classes with `mergeClassProp` from `@/utils/mergeClassProp` — never string
  concatenation, never `cn()` in app code (`cn` is for `components/ui` only). Falsy values are
  skipped, so conditions read naturally:

```tsx
<p className={mergeClassProp(common.hint, styles.saveNote, failed && styles.saveNoteError)} />
<Badge className={isDone ? common.badgeSuccess : common.badgeWarning} />
```

- A common class and a module class used together must not set the same property (their order in
  the stylesheet isn't guaranteed). Put the shared part in common and only the difference in the module.
- Values that change at runtime (a bar's width from data) may use `style={{ width: … }}`. No inline
  `style` for colour, spacing or typography.

### SCSS module gotchas (CSS modules rename classes and keyframes)

- **Theme**: never use the `dark:` variant in modules — the theme tokens switch by themselves. If a
  rule really differs per theme, write `:global(.dark) & { … }`.
- **Animations from tw-animate-css / shadcn** (`animate-in`, `fade-in`, `slide-in-*`,
  `animate-collapsible-*`): apply them inside a `:global` block so the keyframe name isn't renamed,
  and list the utility in the `@source inline(...)` line of `src/styles.css` so its keyframes are
  generated (Tailwind doesn't scan SCSS):

```scss
.calendarPanel {
  &[data-state="open"] :global {
    @apply animate-collapsible-down;
  }
}
```

- **`group-*` / `peer-*` variants** don't work in modules; write the relationship as nested SCSS
  instead (`.option:has([data-state="checked"]) .title { @apply text-primary; }`).
- **shadcn components that set their own line height or size** (`CardTitle`, `FieldDescription`,
  `ItemTitle`…): module classes beat the component's own utilities. When you change a text size on
  them, set the matching line height too (`text-lg leading-7`, `text-sm leading-5`, `text-xs leading-4`).
  `CardHeader` pads its bottom only for a literal `border-b` class: with a module class, add
  `pb-(--card-spacing)` yourself. Don't add `common.cardCompact` to `<Card size="sm">`.

## Rule 3: colours only from theme tokens; light and dark themes

The app has a light and a dark theme (`ThemeToggle` in the dashboard header and the sign-in pages;
light / dark / system, remembered in `localStorage` under `brandbridge.theme`). The `.dark` class on
`<html>` switches every token in `src/styles.css` (`:root` for light, `.dark` for dark), so a
component that uses tokens works in both themes with no extra code.

| Use                    | Utility in `@apply`                                              | Plain CSS                               |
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
| Platform brand marks   | `text-instagram` `text-youtube` `text-bluesky` `text-facebook`   | `var(--instagram)` …                    |

- Never write hex, `rgb()`, `oklch()` or named colours in components or SCSS.
- Never use Tailwind palette colours (`bg-blue-500`, `text-gray-600`). Use the tokens above.
- Need a new colour (e.g. for a status)? Add a token to `:root` **and** `.dark` in
  `src/styles.css`, map it in `@theme inline`, then use it. Check the screen in both themes.
- Theme code: `src/features/theme/` (`ThemeProvider`, `theme.ts`) and `src/components/ThemeToggle.tsx`.
  `index.html` applies the saved theme before React loads, so a dark page doesn't flash white.

## Rule 4: icons come from lucide-react

- Import from `lucide-react`: `import { Megaphone } from "lucide-react";`.
- No other icon libraries, no inline SVG icons, no emoji as icons.
- One exception: platform logos (Instagram, YouTube, Bluesky, Facebook). lucide has no brand icons, so
  render them only through `<PlatformIcon platform=… />` in `src/components/PlatformIcon.tsx`, which
  wraps `@icons-pack/react-simple-icons` and colours them with the platform tokens.
- Icon-only buttons need an `aria-label`. Decorative icons get `aria-hidden`.
- Inside shadcn `Button` the icon is auto-sized. Elsewhere size it with `common.icon` /
  `common.iconSmall` / `common.iconLarge` (or a module class).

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

## Creator setup (A03 → B09) rules

- The flow's steps, order and section of each screen are in `src/features/creators/setup/setupFlow.ts`;
  the backend mirror is `backend/app/services/creator_setup.py`. Change both together.
- **A connected account comes first.** Every step after "Connect accounts" is locked until at least one
  social account is connected: the stepper, the home card and direct URLs all use
  `isStepUnlocked(step, profile)`, and the API refuses the save (409). Don't add a way around it.
- **"Save and continue" saves only that step's sections** with `useSaveStep` (POST `/creators` the
  first time, PUT `/creators/{id}` after). The server moves `setup_step` on and recomputes completeness;
  never compute completeness or the next step on the client.
- **Social accounts are never sent from the browser.** Connecting returns a `connection_id`; the save
  sends `{ social_accounts: [{ connection_id }] }` and the server writes the account, numbers and posts.
- **Connect dialog = URL.** Opening it navigates to `paths.dashboard.creatorSetup.connect(platform)`
  (`/dashboard/setup/creator/accounts/connect/{platform}`). Instagram and YouTube sign in in a **new tab**
  opened inside the click (`openTab()` before any `await`, or browsers block it). The start request
  sends `redirect_uri: oauthRedirectUri(platform)` — this dialog's URL on the current origin, so a local
  run comes back to localhost and the published app to its own domain; never hardcode a host. The
  platform sends the tab back there; the dialog finishes sign-in and closes the tab; the original
  tab polls `GET /integrations/connections/{id}` and shows the server's `progress` and `message`.
  The page the platform returns to is `OAuthReturn` (outside the login guard). When the sign-in
  was started on another site (local Instagram returns through the published app), it forwards
  the code there first (`forwardUrl`), so that site's backend finishes and saves it. Bluesky is a public lookup with no sign-in.
- Progress shown in the dialog comes from the server (`progress`, `message`, `posts_read`,
  `posts_total`); don't fake timings in the UI.
- Rates are shown and required only when the creator ticks **Paid**; "Take a break" switches the
  availability calendar off.

## Hosting

Deep links (e.g. the OAuth return to `/dashboard/setup/creator/accounts/connect/youtube`) must serve
`index.html`. On Azure Static Web Apps that is `public/staticwebapp.config.json`
(`navigationFallback`); keep it when changing the build or hosting.

## Before finishing

Run `npm run lint`, `npm test` and `npm run build`. All three must pass with zero warnings. For UI
changes, look at the screen in both the light and the dark theme.

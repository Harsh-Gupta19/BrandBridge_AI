# Frontend Source Guide

This folder contains the React application source code.

## Mental Model

The frontend should follow this flow:

```text
Route page
  -> feature or shared component
  -> hook
  -> service/API client
  -> FastAPI backend
```

## Folder Responsibilities

```text
src/
|-- App.tsx
|-- styles.css          theme tokens (light :root, dark .dark) and Tailwind setup
|-- common.module.scss  style patterns shared by two or more pages
|-- app/
|-- components/
|-- features/
|-- pages/
|-- services/
|-- hooks/
|-- types/
|-- utils/
|-- config/
|-- i18n/
|-- mocks/
```

## `App.tsx`

Renders the global providers (theme, TanStack Query, router, toasts). Nothing route-specific lives here.

## Styling

- Each component's styles are named classes in its co-located `X.module.scss`, written with
  `@apply` and theme tokens. Shared patterns are in `common.module.scss`. Classes are combined with
  `mergeClassProp` (`utils/mergeClassProp.ts`). See rules 1–3 in `../AGENTS.md`.
- Light and dark themes: `features/theme/` and `components/ThemeToggle.tsx`; tokens in `styles.css`.

## `app/`

Application-level setup.

- `navigation.tsx` is the route tree. Every page is lazy-loaded with React Router's `lazy`, so it is downloaded only when the user first visits it.
- `paths.ts` holds every URL (`paths.dashboard.campaigns`, `paths.dashboard.campaignDetail(id)`) and the dashboard nav items.
- `queryClient.ts` configures TanStack Query.

Never hardcode a URL in a page. Import `paths` and link with it.

## `pages/`

Pages are grouped by section, so the folder tells you where a screen belongs.

```text
pages/
|-- login/LoginPage.tsx
|-- register/RegisterPage.tsx      + RoleOptions, PasswordStrengthMeter, passwordStrength (register-only)
|-- forgot-password/ForgotPasswordPage.tsx
|-- dashboard/
    |-- DashboardLayout.tsx        header + nav shared by every dashboard page
    |-- home/HomePage.tsx
    |-- profile/UserProfilePage.tsx
    |-- campaigns/CampaignsPage.tsx, CampaignDetailPage.tsx
    |-- creators/CreatorsPage.tsx, CreatorProfilePage.tsx
    |-- recommendations/RecommendationsPage.tsx
    |-- proposals/ProposalsPage.tsx
    |-- creator-portal/CreatorPortalPage.tsx
    |-- brand-portal/BrandPortalPage.tsx
```

Files used by only one section (a campaign form, a section-specific card) sit in that section's folder next to its page.

To add a page:

1. Create `pages/dashboard/<section>/<Name>Page.tsx` plus `<Name>Page.module.scss`, and end the page with `export { <Name>Page as Component };`.
2. Add its URL to `app/paths.ts` (and to `dashboardNavItems` if it belongs in the nav).
3. Add `{ path: "<section>", lazy: () => import("@/pages/dashboard/<section>/<Name>Page") }` in `app/navigation.tsx`.

Styling, icon and token rules for pages are in `../AGENTS.md`.

## `components/`

Reusable UI shared across multiple sections. If only one section uses it, keep it in that section's page folder instead.

Examples:

- `ui/` - shadcn/ui primitives (button, card, input, dialog...)
- `ErrorScreen` - renders any error (axios, `useApi`, route, plain `Error`); also the route `errorElement`
- `PageLoader` - centered spinner for a section waiting on data
- `NavigationLoader` - top bar shown while the next lazy page downloads
- `PagePlaceholder`
- `BrandLogo`, `FormError` (inline field error with icon)
- `auth/` - `AuthLayout` (split screen + brand panel), `AuthPanel`, `EmailInput`, `PasswordInput`; shared by login, register and forgot-password
- Future buttons, tables, modals, and shared form controls

## `features/`

Feature-specific code.

Examples:

- `features/auth/` - `authStore.ts` (zustand): in-memory access token, user, `activeRole`, `signIn(response)`; `session.ts`: `bootstrapSession()`, `signOut()`. The refresh token is an httpOnly cookie; nothing auth-related goes in web storage
- `features/creators/`
- `features/campaigns/`
- `features/recommendations/`

If code is only useful for one feature, keep it inside that feature folder.

## `services/`

Backend API calls.

- `Auth/authService.ts` and `Auth/types.ts` - auth calls and their API contracts.
- `Health/healthService.ts` and `Health/types.ts` - health calls and their API contracts.
- `apiClient.ts` - the shared axios instance `api`. Add auth headers and interceptors here.
- `apiError.ts` - `normalizeError()` turns any thrown value into an `AppError` the UI can render.

Do not call `fetch` or `axios` directly in pages.

## `hooks/`

Reusable React hooks.

Use hooks to connect React pages/components to services or shared state.

- `useApi(request, { immediate, onSuccess, onError })` - runs an Axios request and returns `{ data, response, error, errorResponse, isLoading, execute, reset }`. `error` is the normalized UI error; `errorResponse` is the raw Axios response when the server sent one.
- `useAppNavigate()` - returns `{ navigateTo(url, options), goBack() }`. Pass URLs from `paths`.

## `types/`

Shared non-API TypeScript types. API request/response types live alongside their services in `services/<Area>/types.ts`.

Avoid `any`. Prefer explicit types that match backend schemas.

## `utils/`

Small helper functions.

If a helper becomes feature-specific, move it into the matching feature folder.

## `i18n/`

All user-facing text.

- `en.ts` - the English dictionary, grouped by section.
- `translate.ts` - `trans(key, values)` returns plain text and fills `$name`, `<tag/>` and `<tag></tag>` placeholders.
- `Trans.tsx` - `<Trans k values />` for text whose tags must render elements, like links.
- Import both from `@/i18n`. To add a language, create `hi.ts` typed as `Dictionary` and register it in `translate.ts`.

## `config/`

Frontend configuration, especially Vite environment variables.

Vite exposes only variables starting with `VITE_`.

## `mocks/`

Temporary mock data for UI development.

- `handlers.ts` - MSW handlers that answer API calls the backend doesn't implement yet (currently `/auth/login` and `/auth/register`).
- `browser.ts` - runs the MSW handlers inside the axios adapter (no service worker), installed from `main.tsx` in dev when `VITE_API_MOCKS` is `true` or `brands`.

Do not treat mock data as production data.

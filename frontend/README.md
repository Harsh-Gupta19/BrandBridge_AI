# Frontend Guide

The frontend is a React 18 + TypeScript single-page app built with Vite. It holds every screen of
BrandBridge AI for creators and brands: sign-in, the creator and brand setup flows, campaigns,
discovery and matching, opportunities, proposals, collaborations, the wall, search and knowledge
(ask your documents). It calls the FastAPI backend over REST.

- **Setup** (Node, every `VITE_*` setting, tests, deployment): [SETUP.md](SETUP.md)
- **Coding rules** (styling, theme tokens, icons, i18n, routing, API calls, forms): [AGENTS.md](AGENTS.md)
- **Folder layout in more detail:** [src/README.md](src/README.md)

## Stack

React 18, TypeScript, Vite, React Router 6 (data router), TanStack Query, axios, Tailwind CSS v4
(through PostCSS) with SCSS modules, shadcn/ui (Radix), lucide-react icons, react-hook-form + zod,
zustand, MSW (optional in-browser mocks), Vitest + Testing Library, ESLint, Prettier.

## Run, test and build

From `frontend/`:

```bash
npm ci                 # install exactly what package-lock.json pins
npm run dev            # http://localhost:5173 (talks to the backend on http://localhost:8000)
npm run lint           # ESLint, zero warnings allowed
npm test               # Vitest; every API call is mocked
npm run build          # type check + production build into dist/
npm run format         # Prettier
```

## Folder structure

```text
frontend/
├── src/
│   ├── main.tsx, App.tsx      Entry point; App wires the theme, TanStack Query and the router
│   ├── app/                   navigation.tsx (all routes), paths.ts (every URL + the menu),
│   │                          matchingRoutes.tsx,
│   │                          queryClient.ts
│   ├── pages/                 Route-level screens: login/, register/, forgot-password/, and
│   │                          dashboard/<section>/ (creator-setup, brand-setup, campaign-setup,
│   │                          campaigns, creators, collaborations, home, …) with DashboardLayout.tsx
│   ├── features/              Code for one area: auth (route guards, session), creators (setup flow,
│   │                          OAuth return), brands, campaigns, matching, recommendations, proposals,
│   │                          knowledge, knowledgeCampaigns, ai, taxonomy, theme
│   ├── services/              API calls: apiClient.ts (shared axios instance), apiError.ts, and one
│   │                          folder per area (Auth/, Creators/, Brands/, Campaigns/, Matching/,
│   │                          Search/, Knowledge/, Ai/, Proposals/, Wall/, …), each with its
│   │                          service file and types.ts
│   ├── components/            Shared components (ErrorScreen, PageLoader, PlatformIcon, ThemeToggle,
│   │                          SearchPalette, …); components/ui/ is shadcn (don't edit)
│   ├── hooks/                 useApi, useAppNavigate, useAutosave, useHealth
│   ├── config/env.ts          API base URL, prefix and the mocks switch
│   ├── i18n/                  Every user-facing string (en.ts)
│   ├── mocks/                 MSW handlers and sample data (dev only, off by default)
│   ├── types/, utils/, lib/   Shared types and small helpers
│   ├── styles.css             Theme tokens (light and dark)
│   └── common.module.scss     Shared style patterns
├── tests/                     Vitest tests (*.test.ts / *.test.tsx)
├── public/                    Static files, including staticwebapp.config.json for hosting
├── vite.config.ts             Dev server, aliases, VITE_API_BASE_URL / VITE_API_PREFIX handling
└── package.json               Scripts and dependencies
```

## Routing

- **All routes are in `src/app/navigation.tsx`** (`createBrowserRouter`). Each page is
  lazy-loaded: `{ path: "x", lazy: () => import("@/pages/…/XPage") }`, and every page file ends
  with `export { XPage as Component };`.
- **Every URL comes from `src/app/paths.ts`**, which also holds the dashboard menu
  (`dashboardNavItems`). Don't hardcode URL strings in pages.
- **Route guards** (`src/features/auth/RouteGuards`): `AnonymousOnly` for sign-in pages,
  `RequireAuth` and `RequireActiveRole` for the dashboard (creator or brand).
- Navigate in code with `useAppNavigate()` (`navigateTo(paths.…)`); use `<Link to={paths.…}>`
  in JSX.

## Adding a page

1. Create the page under `src/pages/dashboard/<section>/XPage.tsx` with a co-located
   `XPage.module.scss`, and end the file with `export { XPage as Component };`.
2. Add its URL to `src/app/paths.ts`.
3. Register the route in `src/app/navigation.tsx` with `lazy: () => import(...)`.
4. If users need it in the menu, add it to `dashboardNavItems` in `src/app/paths.ts`.
5. Put every string in `src/i18n/en.ts`, and add a test under `tests/`.
6. Check the page in both the light and the dark theme, then run lint, tests and build.

## Calling backend APIs

```text
Page → useApi (or TanStack Query) → services/<Area>/… → api (axios, src/services/apiClient.ts) → /api/v1/…
```

- All HTTP goes through the shared axios instance `api` in `src/services/apiClient.ts`; never call
  `fetch` or `axios` directly in a component. Paths are relative to `/api/v1`.
- Pass the `signal` through so requests are cancelled when the page unmounts.
- Show loading with `<PageLoader />`, `<Skeleton />` or `<Spinner />`, and errors with
  `<ErrorScreen error={…} />`.
- **Mocks:** with `VITE_API_MOCKS=true` in `npm run dev`, creator and social-connection calls are
  answered by the MSW handlers in `src/mocks/` (offline work, demos). By default the app calls the
  real backend.

## Feature switches

Some screens are off unless switched on in `frontend/.env.development.local` (and the matching
backend setting in the root `.env`):

| Switch | Screens |
|---|---|
| `VITE_MATCHING_V2_ENABLED` | Matching screens: campaign terms, discovery, results, exclusions, opportunities |
| `VITE_AI_CHAINS_ENABLED` | AI summaries ("In a sentence"), proposal drafts, brief parser |
| `VITE_AI_WORKFLOW_ENABLED` | Drafts through the LangGraph workflow |
| `VITE_RAG_ENABLED` | Knowledge: ask your documents |
| `VITE_RAG_CONVERSATIONS_ENABLED` | Saved Ask conversations: history list and "New conversation" |
| `VITE_RAG_SAMPLE_GUIDELINES_ENABLED` | AI sample guidelines in Knowledge |
| `VITE_CONTENT_ANALYSIS_ENABLED` | Content-model summary on "What you create" |

Restart `npm run dev` after changing a switch. Details: [SETUP.md](SETUP.md).

## API URL and deployment

**Deployed app:** https://brandbridge-ai.com (Azure Static Web Apps; default host
https://blue-grass-098369100.3.azurestaticapps.net). Every push to `main` builds and deploys it through
`.github/workflows/azure-static-web-apps-blue-grass-098369100.yml`, with `VITE_API_BASE_URL`
defaulting to the deployed API, https://brandbridgeai-api-dsf5bwe0bag6a4cq.centralindia-01.azurewebsites.net.

`vite.config.ts` loads `VITE_API_BASE_URL` and `VITE_API_PREFIX` for the selected Vite mode. The
base URL is the backend origin (without `/api/v1`); the prefix defaults to `/api/v1`. Development
defaults to `http://localhost:8000`. Other modes default to same-origin `/api/v1`, which requires
the hosting server to route `/api/v1` to the backend.

```sh
# Local development: optional settings in .env.development.local
npm run dev

# Production build against a separate API host
VITE_API_BASE_URL=https://api.example.com npm run build
```

`VITE_` values are embedded at build time and are public, so never put secrets in them. For a
separate API host, add the deployed frontend origin to the backend's `CORS_ORIGINS`. Deep links
(for example the OAuth return URL) must serve `index.html`; on Azure Static Web Apps that is
`public/staticwebapp.config.json`.

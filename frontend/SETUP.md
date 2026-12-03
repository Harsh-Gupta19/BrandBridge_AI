# Frontend setup

How to install, configure, run, test and build the React frontend, and what every setting does.
Start with the project-wide guide, [../SETUP.md](../SETUP.md), for the overview and the first
run. The folder layout is in [README.md](README.md); the coding rules (SCSS modules, theme
tokens, i18n, routing, API calls) are in [AGENTS.md](AGENTS.md).

All commands below run from `frontend/`.

## 1. Node and dependencies

| Tool | Version |
|---|---|
| Node.js | 20 (what CI uses). 22 also works; 25+ needs one flag for the tests (section 6). |
| npm | the one that comes with Node |

```bash
npm ci          # installs exactly what package-lock.json lists (use npm install only to add packages)
```

Stack: React 18, TypeScript, Vite 5, React Router 6 (data router), Tailwind CSS 4 with SCSS
modules, shadcn/ui, TanStack Query, axios, zustand, react-hook-form + zod, MSW for mocks,
Vitest + Testing Library for tests.

## 2. Scripts

| Command | What it does |
|---|---|
| `npm run dev` | Development server on http://localhost:5173, reloads on save |
| `npm run lint` | ESLint. **Zero warnings allowed**; CI fails on any warning. |
| `npm test` | Vitest unit tests (jsdom, all API calls mocked) |
| `npm run build` | Type-check (`tsc -b`), then a production build into `dist/` |
| `npm run format` | Prettier on every file |

## 3. Where the frontend reads its settings

Vite reads `VITE_*` variables from files in `frontend/` when it starts. In development mode it
loads these files in order, and later ones win:

1. `.env`
2. `.env.local`
3. `.env.development`
4. `.env.development.local` ← **put your local settings here**

Two more rules:
- **A `VITE_*` variable set in your shell wins over every file**, for example
  `VITE_API_BASE_URL=http://localhost:8010 npm run dev`.
- **Restart `npm run dev` after changing a setting.** Vite reads them only at start-up.

`.env.example` is the committed template. Every `*.local` file is git-ignored. A new setting must
also be declared in `src/vite-env.d.ts`, so TypeScript knows it.

A minimal `frontend/.env.development.local`:

```env
# Matching v3.1 screens; needs MATCHING_V2_ENABLED=true on the API
VITE_MATCHING_V2_ENABLED=true
```

## 4. Environment variables reference

Every flag is "on" only when its value is exactly `true`.

| Variable | Default | Meaning | Backend counterpart |
|---|---|---|---|
| `VITE_API_BASE_URL` | `http://localhost:8000` in development and tests; empty (same origin) in other modes | The backend's origin, **without** `/api/v1` | The backend's address must allow this frontend in `CORS_ORIGINS` |
| `VITE_API_PREFIX` | `/api/v1` | Path prefix added to every call | `API_V1_PREFIX` |
| `VITE_API_MOCKS` | `false` | `true` answers creator and social calls from the in-browser MSW mocks instead of the backend. For building screens before an endpoint exists. | none |
| `VITE_MATCHING_V2_ENABLED` | `false` | Matching v3.1 screens: D08 terms, recommendations (E01), match detail (E02 / B12), exclusions (E03), shortlist (E04 / E05), opportunity sections (B11), brand page (B16). Off: the older screens, and the new routes don't exist. | `MATCHING_V2_ENABLED` |
| `VITE_AI_CHAINS_ENABLED` | `false` | E02 "In a sentence", the AI summary of a match | `AI_CHAINS_ENABLED` (+ `MATCHING_V2_ENABLED`) |
| `VITE_AI_WORKFLOW_ENABLED` | `false` | E05 drafts through the LangGraph flow, with the approval step | `AI_WORKFLOW_ENABLED` |
| `VITE_RAG_ENABLED` | `false` | Knowledge (ask your documents): the brand page and the creator's campaign panel | `RAG_ENABLED` |
| `VITE_RAG_SAMPLE_GUIDELINES_ENABLED` | `false` | Labels answers that cite an AI sample guideline | `RAG_SAMPLE_GUIDELINES_ENABLED` |
| `VITE_RAG_CONVERSATIONS_ENABLED` | `false` | Saved Ask conversations: the history list and "New conversation" | `RAG_CONVERSATIONS_ENABLED` |
| `VITE_CONTENT_ANALYSIS_ENABLED` | `false` | The content-model summary on "What you create" instead of the hashtag-based card | `CONTENT_ANALYSIS_ENABLED` |

**Switch a feature on both sides.** If only the frontend switch is on, the screens call routes
that answer 404. If only the backend switch is on, nobody sees the feature.

**AI features may still show template text.** That happens when the backend has no LLM key, or
when the data is real and `GROQ_ZDR_CONFIRMED` is off. See [../SETUP.md](../SETUP.md#6-feature-switches-keep-both-sides-in-step).

## 5. Talking to the backend

- **Every call goes through the shared axios client** in `src/services/apiClient.ts`. Its base
  URL is `VITE_API_BASE_URL + VITE_API_PREFIX`.
- **Sign-in uses an httpOnly refresh cookie** set by the backend on `/api/v1/auth`. In
  development the frontend (`localhost:5173`) and the backend (`localhost:8000`) count as the
  same site, so the cookie works over plain http.
- **To use a backend on another port**, start the frontend with
  `VITE_API_BASE_URL=http://localhost:<port>`, and start that backend with your frontend's
  address in `CORS_ORIGINS`.
- **YouTube and Instagram sign-in only work on addresses registered with Google and Meta**
  (normally `http://localhost:5173`). The frontend sends its own connect-dialog URL as the
  redirect, so on another port the platform refuses it. Bluesky works anywhere.
  Details: [../backend/SETUP.md](../backend/SETUP.md#8-social-sign-in-youtube-instagram-bluesky).

## 6. Tests

```bash
npm test
```

- **No backend is needed.** Tests run in jsdom, mock the services with `vi.spyOn`, or use the
  MSW handlers in `src/mocks/`.
- **The shared test setup** is `tests/setup.ts`. It adds what jsdom lacks (`ResizeObserver`) and
  makes React Router's navigations work with Node's own `Request`.
- **On Node 25 or newer**, Node's built-in `localStorage` hides jsdom's, and most tests fail
  with `localStorage.clear is not a function`. Run them as:

  ```bash
  NODE_OPTIONS=--no-experimental-webstorage npm test
  ```
- **A "Response for preflight has invalid HTTP status code" message in the output** is not a
  failure. It means a component made a real request that no test mocked, and something on
  `localhost:8000` answered it.
- **Don't give fixtures a fixed date that will pass.** Screens change once a campaign's end date
  is behind today. Compute such dates from `Date.now()`.

## 7. Building and deploying

```bash
npm run build                                                   # development defaults
VITE_API_BASE_URL=https://api.example.com npm run build -- --mode production
```

- **`--mode staging` and `--mode production`** load `.env.staging(.local)` and
  `.env.production(.local)` respectively.
- **Outside development, `VITE_API_BASE_URL` defaults to empty**, so the app calls `/api/v1` on
  its own origin. Set it when the API is on another domain.
- **Feature flags are baked in at build time.** Set the `VITE_*` flags you want in the build
  environment.
- **Hosting is Azure Static Web Apps.** `public/staticwebapp.config.json` sends every deep link
  (e.g. the OAuth return to `/dashboard/setup/creator/accounts/connect/youtube`) to
  `index.html`. Keep it when changing the build or hosting.
- **A new frontend domain** needs its origin in the backend's `CORS_ORIGINS`, and its four OAuth
  redirect URIs registered with Google and Meta.

## 8. Troubleshooting

| Symptom | Fix |
|---|---|
| "Can't reach the server" | The backend isn't running at `VITE_API_BASE_URL`, or the frontend's address is missing from the backend's `CORS_ORIGINS` |
| Old screens for Discover, Opportunities or Search | Set the `VITE_*` flags (section 4) and restart `npm run dev` |
| A flag change has no effect | Vite reads settings only at start-up; restart it. Also check the value is exactly `true`. |
| Port 5173 is taken | Another checkout is running. Stop it, or use `npx vite --port 5174 --strictPort` (and allow 5174 in the backend's `CORS_ORIGINS`). |
| `node` fails with `Library not loaded: libicu…` | Your Homebrew Node is broken: `brew reinstall node`, or use another Node install |
| ESLint fails on `react-refresh/only-export-components` | A component file also exports a non-component. Move the helper into a `.ts` file. |

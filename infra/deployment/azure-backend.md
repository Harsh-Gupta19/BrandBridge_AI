# Deploy the backend to Azure App Service

This guide deploys the FastAPI backend as a Linux custom container. The database can remain in Supabase; the backend reads its connection from `DATABASE_URL`. Do not deploy the root `.env` file or put secrets in the container image.

## 1. Build and publish the backend image

Create an Azure Container Registry (ACR) and an App Service web app configured for a Linux custom container. In ACR, create a repository such as `brandbridge-api` and push an image tagged `latest` (or, preferably, a version tag).

From the repository root, with Docker Desktop's Linux engine running and Azure CLI logged into the right subscription:

```powershell
az login
az account set --subscription "<subscription-id>"
az acr login --name <registry-name>
docker build -t <registry-name>.azurecr.io/brandbridge-api:latest ./backend
docker push <registry-name>.azurecr.io/brandbridge-api:latest
```

In App Service, select that image from ACR under **Deployment Center** (or **Container settings**). Prefer managed identity and a pull role for the App Service (`AcrPull`, or `Container Registry Repository Reader` when the registry uses ABAC repository permissions, as `brandbridgeai` does) over storing registry passwords.

The Dockerfile starts Uvicorn on port `8000`. Set the App Service container port / `WEBSITES_PORT` to `8000` if required by the selected App Service container configuration. The container does not run Alembic migrations automatically.

### Repeat deploys: `scripts/deploy_api.ps1`

For the existing `brandbridgeai-api` web app, the script does the build, push, switch and checks
in one command. Run it from a clean checkout of the commit to deploy (Docker Desktop running,
`az login` done). Run any new Alembic migration first; the script does not touch the database.

```powershell
.\scripts\deploy_api.ps1 -DryRun -ExpectPath /api/v1/<path-new-in-this-build>   # look first
.\scripts\deploy_api.ps1 -ExpectPath /api/v1/<path-new-in-this-build>           # deploy
```

- **Tag:** `<yyyy-MM-dd>-<short commit>` by default, or `-Tag`.
- **Stages:** record the running image → `az acr login` → `docker build` → `docker push` → check
  the tag is in ACR → set the image and restart → wait up to `-HealthMinutes` (default 8) for
  `/health` = 200 and, with `-ExpectPath`, for `/openapi.json` to list that path (so the old
  container answering during the swap is not taken for the new one) → show the flags as
  true/false → after `-LogWaitMinutes` (default 3), count 5xx, tracebacks, import errors and
  `CRITICAL` in the container logs since the switch.
- **Automatic rollback:** if the new image never becomes healthy, the script switches back to the
  previous image, restarts, checks `/health` and exits 1.
- **`-DryRun`:** reads the current image and flags, prints every stage and command, and builds,
  pushes, switches and writes nothing.
- **`-LogsOnly`:** read-only check of what is running now: image, `/health` (+ `-ExpectPath`),
  flags and log counts since the last deploy (or `-LogsSinceUtc`).
- **Manual rollback:** `.\scripts\deploy_api.ps1 -SkipBuild -Tag <previous tag>` switches to a tag
  already in ACR without building.
- **`scripts/.last_deploy.json`** (gitignored) is written before any build or change: previous
  image and tag (the rollback target), new image, commit, start time and `result`
  (`started`, `deployed` or `rolled_back`).
- **Secrets:** the script never prints app settings or connection strings. `az webapp config
  container set` echoes the registry password, so it runs with `-o none` and its output is never
  shown, even on failure. Each failed stage prints its name, exit code and last 20 output lines.

Local Docker is used because `az acr build` currently fails on this registry with "when
specifying push, at least one credential is required".

## 2. Configure App Service settings

Under **Settings → Environment variables** (or **Configuration**, depending on the portal view), add these settings:

| Name | Initial value |
| --- | --- |
| `APP_ENV` | `production` |
| `APP_NAME` | `BrandBridge AI API` |
| `API_V1_PREFIX` | `/api/v1` |
| `JWT_SECRET` | A unique random secret of at least 32 characters |
| `CORS_ORIGINS` | Empty for the first backend-only health check; later, the exact frontend origin |
| `DATABASE_URL` | Supabase connection string when ready to connect the database |

`JWT_SECRET` is required in production by application validation. For an initial health-only deployment, database connectivity is not checked by `/health`; configure `DATABASE_URL` before using endpoints that access data. Store secrets in Key Vault and use Key Vault references for `JWT_SECRET` and `DATABASE_URL`. Use App Service settings only for non-secret configuration. Restart the web app after setting or changing app settings.

Add optional settings such as provider credentials and `SOCIAL_TOKEN_ENCRYPTION_KEY` only when those integrations are configured. The latter must be set before storing social OAuth tokens.

## 3. Verify the deployment

After the App Service starts, open:

```text
https://<app-name>.azurewebsites.net/health
https://<app-name>.azurewebsites.net/api/v1/health
```

Both endpoints should return a small JSON response with status `ok`. If the container does not start, inspect **Monitoring → Log stream** and confirm the image tag, port `8000`, and required production `JWT_SECRET` setting.

## 4. Connect Supabase and the frontend later

When ready to connect Supabase, put the encoded Supabase Postgres URL in Key Vault as `DATABASE_URL`, reference it from App Service, then restart the app. Run the repository's Alembic migrations from a trusted environment with that database URL before using schema-dependent endpoints. Do not run migrations as an App Service startup command.

Once the frontend is deployed, set `CORS_ORIGINS` to its exact HTTPS origin, for example `https://<frontend>.azurestaticapps.net`, then save and restart the backend. Add the custom domain origin too if one is configured.

For repeat deployments, automate image build/push and App Service update in GitHub Actions. Keep Azure and registry credentials in GitHub/Azure secret stores, not in workflow source.

## Current Azure frontend and local development

The frontend is hosted at https://blue-grass-098369100.3.azurestaticapps.net.
This is the frontend origin, not the FastAPI backend URL.

The Azure Static Web Apps workflow defaults to this confirmed backend origin:

```text
https://brandbridgeai-api-dsf5bwe0bag6a4cq.centralindia-01.azurewebsites.net
```

It supplies `VITE_API_PREFIX=/api/v1` and `VITE_API_MOCKS=false` and publishes
Vite's `dist` folder. No GitHub variable is required for this default. To override
it later, set the repository Actions variable `VITE_API_BASE_URL` to another
backend HTTPS origin, without `/api/v1`. An existing variable takes precedence.
Rebuild and redeploy after changes: Vite embeds the API URL during the build.

Feature flags come from repository Actions variables of the same name and default to
`false` when unset: `VITE_CONTENT_ANALYSIS_ENABLED`, `VITE_RAG_ENABLED`,
`VITE_MATCHING_V2_ENABLED`, `VITE_AI_CHAINS_ENABLED` and `VITE_AI_WORKFLOW_ENABLED`. Turn one on
by setting its variable to `true` and re-running the workflow (each is embedded at build time).
Switch on the matching backend setting on App Service first (for example
`AI_WORKFLOW_ENABLED` before `VITE_AI_WORKFLOW_ENABLED`).

On the Azure **backend App Service**, set this environment variable:

```env
CORS_ORIGINS=https://blue-grass-098369100.3.azurestaticapps.net,http://localhost:5173
```

Save and restart the backend. This documentation does not change settings in
Azure. Preview deployments have different origins and must be allowed separately
if they need API access.

Local development remains unchanged: `npm run dev` in `frontend/` calls
`http://localhost:8000/api/v1` by default. Run the backend locally on port 8000.
The GitHub variable only affects the Azure build; it does not change local Vite
settings. Use `frontend/.env.development.local` only if a local override is needed.

The separate `azurestaticapps.net` and backend hostnames also require a refresh
cookie/CSRF review: the current `SameSite=strict` refresh cookie does not support
cross-site refresh. CORS alone does not fix this. Use a same-site domain/proxy
arrangement or implement cross-site cookie and CSRF handling before treating
production authentication as complete.

## YouTube connection returns HTTP 500 before Google sign-in

A plain 500 on `POST /api/v1/integrations/youtube/connections` means the API
raised an unhandled exception. Check App Service Log stream for the traceback;
it is not enough to diagnose the exception from browser headers alone.

One reproducible cause is a missing/invalid `SOCIAL_TOKEN_ENCRYPTION_KEY`.
YouTube setup encrypts its PKCE verifier before saving the connection. The key
must be URL-safe base64 encoding of exactly 32 random bytes, not an arbitrary
password. The API now returns a safe JSON 503 for this configuration failure and
logs the configuration reason without logging the key or verifier.

In the backend App Service settings, configure `SOCIAL_TOKEN_ENCRYPTION_KEY`
through a secret/Key Vault reference, then restart. If encrypted tokens already
exist in this database, use the original key that encrypted them; do not replace
it with a new key. A local `.env` is not automatically deployed to Azure.
For a new installation with no existing encrypted credentials, generate a key
locally and store its output securely (never commit it):

```bash
python3 -c 'import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())'
```

Also configure `YOUTUBE_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and
the appropriate OAuth redirect URI. The frontend's origin must be allowed in
`CORS_ORIGINS`, and its exact connect-dialog redirect URI must be registered in
Google Cloud. Missing Google credentials and lookup failures already take handled
error paths; they do not explain this particular unhandled encryption exception.
If the traceback instead reports a missing table/column, inspect the migration
state against the target database before running the documented migration step.

## Google sign-in returns to login in the callback tab

The frontend handles recognized YouTube/Instagram connect-dialog returns containing
OAuth state and a code/provider error before mounting authenticated dashboard routes.
It skips session bootstrap in this callback tab and submits the single-use state to
`/integrations/{platform}/oauth/complete`, whose backend state validation remains
required. No dashboard route is made public. Completion is deduplicated under
React StrictMode, and success closes the tab after notifying the opener; the original
tab also polls. If the browser prevents closing, a manual close action is displayed.

Deploy the frontend update to activate this fix. Verify that Google redirects to
the exact frontend connect-dialog URL registered for the published site, not localhost.
Deploy the latest backend if it still lacks per-connection redirect handling. This
fix does not change refresh cookie policy: ordinary reload/login persistence across
unrelated frontend and API domains still needs separate cookie/CSRF configuration.

## Nightly matching job (`bb-matching-nightly`)

Matches go stale as campaigns end and new ones publish. A Container Apps scheduled Job in
`bb-env` refreshes them every night at **21:30 UTC (03:00 IST)** by running, from the **API
image** (the Dockerfile copies `scripts/discovery.py`; no model files are needed):

```
python -m scripts.discovery generate-all --apply --yes-scheduled
```

- `--yes-scheduled` skips the typed confirmation **only** when `MATCHING_SCHEDULED_RUN=true` is
  in the environment (only this job has it); otherwise the command refuses and exits 1.
- It prints one JSON line at the end: `run_id`, `campaigns`, `rows_written`, `rows_removed`,
  `ended_purged`, `failed`, `seconds`. A campaign that fails is rolled back and listed in
  `failed`; the others still run, and the job then exits 1 so the execution shows **Failed**.
- Creator tops on campaigns that are no longer live are removed in the same run (A1).
  `MATCHING_KEEP_ENDED_DAYS` (default 0 = keep for ever) can later remove the per-campaign rows
  of campaigns that ended more than N days ago.
- Database: the Supabase **session pooler** (port 5432), stored as the job secret
  `database-url`, entered masked by the script.
- How the script talks to Azure (30 Nov 2026): the start command, its arguments and the secret are
  sent in the body of a REST PATCH (`az rest`), not as `az` flags. `az containerapp job update
  --command/--args` is rejected, and on Windows `az` is `az.cmd`, so a secret on the command line
  passes through `cmd.exe`, where `& % ^ | !` break it. The body is a temporary owner-only file,
  overwritten and deleted when the script ends; `az` only sees its path. `-Update` sends the whole
  container section (image, command, resources, variables) and leaves the secret as it is, so it
  replaces any variable added to the job by hand.

Create, update, run now, pause:

```powershell
.\infra\deployment\nightly_matching_job.ps1 -ImageTag <api tag> -RunNow
.\infra\deployment\nightly_matching_job.ps1 -ImageTag <new tag> -Update
.\infra\deployment\nightly_matching_job.ps1 -Disable      # or -Enable
```

Sizing: 1 vCPU / 2Gi, replica timeout 7200 s. A local dry run over 216 live campaigns took
12.4 min on one core with a 620 MB peak; the real run on 29 Nov took about 31 min, so expect
30-50 minutes a night. The run is CPU-bound, so more replicas would not help.

Check runs and logs:

```bash
az containerapp job execution list -n bb-matching-nightly -g rg-brandbridgeai-dev -o table
az containerapp job logs show -n bb-matching-nightly -g rg-brandbridgeai-dev --container bb-matching-nightly --follow false
```

The last log line is the JSON summary. Status `Succeeded` plus `failed: []` is a good night.
Disable with `-Disable` (the schedule is set to a date that never occurs) or remove the job with
`az containerapp job delete -n bb-matching-nightly -g rg-brandbridgeai-dev`. Until it runs,
`python -m scripts.discovery generate-all --apply` by hand does the same thing.

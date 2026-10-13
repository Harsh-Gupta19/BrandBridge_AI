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

In App Service, select that image from ACR under **Deployment Center** (or **Container settings**). Prefer managed identity and `AcrPull` permission for the App Service over storing registry passwords.

The Dockerfile starts Uvicorn on port `8000`. Set the App Service container port / `WEBSITES_PORT` to `8000` if required by the selected App Service container configuration. The container does not run Alembic migrations automatically.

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

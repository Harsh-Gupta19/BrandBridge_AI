import React from "react";
import ReactDOM from "react-dom/client";

import { bootstrapSession } from "./features/auth/session";

import { App } from "./App";
import { env } from "./config/env";
import "./styles.css";

async function enableApiMocks() {
  if (!env.useApiMocks) return;
  const [{ installApiMocks }, { api }] = await Promise.all([
    import("./mocks/browser"),
    import("./services/apiClient"),
  ]);
  // Requests without a mock handler (e.g. /health) go to the real backend.
  installApiMocks(api);
  // A service worker left over from the old mock setup would intercept requests a second time.
  const registrations = await navigator.serviceWorker?.getRegistrations?.();
  await Promise.all(
    (registrations ?? [])
      .filter((registration) => registration.active?.scriptURL.endsWith("/mockServiceWorker.js"))
      .map((registration) => registration.unregister()),
  );
}

void enableApiMocks().then(() => {
  void bootstrapSession();
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <App />
    </React.StrictMode>,
  );
});

import React from "react";
import ReactDOM from "react-dom/client";

import { App } from "./App";
import { env } from "./config/env";
import "./styles.css";

async function enableApiMocks() {
  if (!env.useApiMocks) return;
  const { worker } = await import("./mocks/browser");
  // Requests without a mock handler (e.g. /health) go to the real backend.
  await worker.start({ onUnhandledRequest: "bypass" });
}

void enableApiMocks().then(() => {
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <App />
    </React.StrictMode>,
  );
});

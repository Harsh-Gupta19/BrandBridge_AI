import React from "react";
import ReactDOM from "react-dom/client";
import "@fontsource-variable/geist";

import { MonasteryApp } from "./MonasteryApp";
import { ThemeProvider } from "@/features/theme/ThemeProvider";
import "@/styles.css";

// Entry of the standalone viewer (monastery.html); the app's own entry is src/main.tsx.
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ThemeProvider>
      <MonasteryApp />
    </ThemeProvider>
  </React.StrictMode>,
);

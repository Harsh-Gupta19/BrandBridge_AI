import { useState } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router-dom";

import { OAuthReturn } from "@/features/creators/setup/OAuthReturn";
import { readOAuthReturn } from "@/features/creators/setup/readOAuthReturn";

import { router } from "@/app/navigation";
import { queryClient } from "@/app/queryClient";
import { PageLoader } from "@/components/PageLoader";
import { Toaster } from "@/components/ui/sonner";
import { ProjectAssistant } from "@/features/project-assistant/ProjectAssistant";
import { isProjectAssistantEnabled } from "@/features/project-assistant/flags";
import { ThemeProvider } from "@/features/theme/ThemeProvider";

export function App() {
  const [callback] = useState(() => readOAuthReturn(window.location));
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        {callback ? (
          <OAuthReturn callback={callback} />
        ) : (
          <RouterProvider router={router} fallbackElement={<PageLoader fullPage />} />
        )}
        {!callback && isProjectAssistantEnabled() && <ProjectAssistant />}
        <Toaster position="bottom-right" richColors closeButton />
      </QueryClientProvider>
    </ThemeProvider>
  );
}

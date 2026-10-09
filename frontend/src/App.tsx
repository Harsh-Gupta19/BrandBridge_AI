import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router-dom";

import { router } from "@/app/navigation";
import { queryClient } from "@/app/queryClient";
import { PageLoader } from "@/components/PageLoader";

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} fallbackElement={<PageLoader fullPage />} />
    </QueryClientProvider>
  );
}
  
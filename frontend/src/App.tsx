import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router-dom";

import { router } from "@/app/navigation";
import { queryClient } from "@/app/queryClient";
import { PageLoader } from "@/components/PageLoader";
import { Toaster } from "@/components/ui/sonner";

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} fallbackElement={<PageLoader fullPage />} />
      <Toaster position="bottom-right" richColors closeButton />
    </QueryClientProvider>
  );
}
  
import { useNavigation } from "react-router-dom";

import { Spinner } from "@/components/ui/spinner";
import { trans } from "@/i18n";

// While the next lazy page is downloading, the current page stays on screen.
// This shows a top progress bar + spinner so the click doesn't feel ignored.
export function NavigationLoader() {
  const navigation = useNavigation();
  if (navigation.state === "idle") return null;

  return (
    <>
      <div aria-hidden className="fixed inset-x-0 top-0 z-50 h-0.5 animate-pulse bg-primary" />
      <div className="fixed top-3 right-4 z-50 flex items-center gap-2 rounded-full border bg-background/90 px-3 py-1 text-xs text-muted-foreground shadow-sm backdrop-blur">
        <Spinner className="size-3.5" />
        {trans("common.loading")}
      </div>
    </>
  );
}

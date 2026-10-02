import { Spinner } from "@/components/ui/spinner";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";

type PageLoaderProps = {
  label?: string;
  fullPage?: boolean;
  className?: string;
};

// Centered spinner for first app load and for sections waiting on data.
export function PageLoader({
  label = trans("common.loading"),
  fullPage,
  className,
}: PageLoaderProps) {
  return (
    <div
      className={cn(
        "flex items-center justify-center gap-2 text-sm text-muted-foreground",
        fullPage ? "min-h-svh" : "min-h-80",
        className,
      )}
    >
      <Spinner className="size-5" />
      <span>{label}</span>
    </div>
  );
}

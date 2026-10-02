import { trans } from "@/i18n";
import { cn } from "@/lib/utils";

type BrandLogoProps = {
  className?: string;
};

export function BrandLogo({ className }: BrandLogoProps) {
  return (
    <span className={cn("inline-flex items-center gap-3", className)}>
      <span
        aria-hidden
        className="flex size-7 items-center justify-center rounded-lg bg-panel ring-1 ring-border"
      >
        <span className="size-2.5 rounded-full bg-primary" />
      </span>
      <span className="font-heading text-base font-bold whitespace-nowrap text-foreground">
        {trans("common.appName")}
      </span>
    </span>
  );
}

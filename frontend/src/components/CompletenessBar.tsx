import { Progress } from "@/components/ui/progress";
import { cn } from "@/lib/utils";

type CompletenessBarProps = {
  /** 0–1. */
  score: number;
  /** 0–1. A tick marks it; the bar turns green once the score reaches it. */
  threshold: number;
  label: string;
  className?: string;
};

// Profile completeness bar with the publish line marked. Used by the home hub and the setup rail.
export function CompletenessBar({ score, threshold, label, className }: CompletenessBarProps) {
  const percent = Math.round(score * 100);
  const reached = score >= threshold;

  return (
    <div className={cn("relative py-1", className)}>
      <Progress
        value={percent}
        aria-label={label}
        className={cn("h-1.5", reached ? "*:data-[slot=progress-indicator]:bg-success" : undefined)}
      />
      {/* The publish line is always 60%, so a fixed utility places it. */}
      <span
        aria-hidden
        className={cn(
          "absolute inset-y-0 w-0.5 rounded-full bg-foreground",
          threshold === 0.6 ? "left-3/5" : "hidden",
        )}
      />
    </div>
  );
}

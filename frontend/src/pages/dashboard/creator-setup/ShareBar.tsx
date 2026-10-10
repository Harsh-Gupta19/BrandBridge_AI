import { Progress } from "@/components/ui/progress";
import { toWholePercent } from "@/features/creators/setup/format";

// "Millet & grains ▬▬▬▬ 41%": one topic or language share from the post analysis.
export function ShareBar({ label, share }: { label: string; share: number }) {
  return (
    <div className="grid grid-cols-[minmax(0,9rem)_1fr_2.5rem] items-center gap-3 text-xs">
      <span className="truncate">{label}</span>
      <Progress value={toWholePercent(share)} aria-hidden className="h-1.5" />
      <span className="text-right font-medium tabular-nums">{toWholePercent(share)}%</span>
    </div>
  );
}

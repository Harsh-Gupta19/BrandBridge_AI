import { Progress } from "@/components/ui/progress";
import { toWholePercent } from "@/features/creators/setup/format";

import styles from "./ShareBar.module.scss";

// "Millet & grains ▬▬▬▬ 41%": one topic or language share from the post analysis.
export function ShareBar({ label, share }: { label: string; share: number }) {
  return (
    <div className={styles.root}>
      <span className={styles.label}>{label}</span>
      <Progress value={toWholePercent(share)} aria-hidden className={styles.bar} />
      <span className={styles.value}>{toWholePercent(share)}%</span>
    </div>
  );
}

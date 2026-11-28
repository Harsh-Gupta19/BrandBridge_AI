import type { CostDetail } from "../../data/types";
import { mt } from "../../strings";
import { DetailTable } from "./DetailTable";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

import styles from "../views.module.scss";

const SYSTEMS = ["A", "B", "C1"];

// Cost and efficiency: the size of model C1 and how many posts per second each pipeline handles.
export function CostView({ cost }: { cost: CostDetail }) {
  const c1 = cost.c1;
  const p = cost.pipeline_cpu_6_threads;
  return (
    <div className={styles.view}>
      <div className={styles.cardGrid}>
        <Card>
          <CardHeader>
            <CardDescription>{mt("cost.params")}</CardDescription>
            <CardTitle className={styles.bigNumber}>
              {mt("cost.millions", { n: c1.parameters_trained_m })} /{" "}
              {mt("cost.millions", { n: c1.parameters_total_m })}
            </CardTitle>
          </CardHeader>
          <CardContent className={styles.cardNote}>
            {mt("cost.paramsNote", { mb: c1.adapter_mb_fp16 })}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardDescription>{mt("cost.gpu")}</CardDescription>
            <CardTitle className={styles.bigNumber}>
              {mt("cost.perSecond", { n: c1.gpu_l4_posts_per_s })}
            </CardTitle>
          </CardHeader>
          <CardContent className={styles.cardNote}>
            {mt("cost.cpuForward", { n: c1.cpu_6_threads_forward_posts_per_s })}
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>{mt("cost.pipelineTitle")}</CardTitle>
          <CardDescription>
            {mt("cost.pipelineHint", { cpu: p.cpu_model, posts: p.posts_timed })}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <DetailTable
            head={[mt("common.system"), mt("cost.used"), mt("cost.sorted")]}
            rows={SYSTEMS.map((s) => [
              s,
              mt("cost.perSecond", { n: p.used[`${s}_posts_per_s`] }),
              mt("cost.perSecond", { n: p.length_sorted_supplementary_D168[`${s}_posts_per_s`] }),
            ])}
          />
          <p className={styles.cardNote}>{mt("cost.budget")}</p>
        </CardContent>
      </Card>
    </div>
  );
}

import { LineChart } from "../../components/LineChart";
import { count, f3, words } from "../../data/format";
import type { Phase8Detail } from "../../data/types";
import { mt } from "../../strings";
import { DetailTable } from "./DetailTable";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

import styles from "../views.module.scss";

const KS = ["5", "10", "20", "50", "100"];

// Extensibility: a hidden label added back with k examples (AP vs k), the balanced head update's
// F1, and label discovery. Vectors of model C (Phase 8).
export function ExtensibilityView({ p8 }: { p8: Phase8Detail }) {
  const c = p8.fewshot.C ?? {};
  const dims = Object.keys(c);
  const balanced = p8.balanced_head_update.C?.head_update_balanced ?? {};
  const sub = c.subcategory;
  return (
    <div className={styles.view}>
      <Card>
        <CardHeader>
          <CardTitle>{mt("ext.apTitle")}</CardTitle>
          <CardDescription>{mt("ext.apHint")}</CardDescription>
        </CardHeader>
        <CardContent className={styles.chartRow}>
          <LineChart
            label={mt("ext.apTitle")}
            x={KS.map((k) => `k = ${k}`)}
            series={dims.map((d, i) => ({
              name: words(d),
              values: KS.map((k) => c[d].methods.head_update?.[k]?.ap.mean ?? null),
              emphasis: i === 0,
            }))}
          />
          <DetailTable
            head={[mt("ext.label"), mt("ext.zeroShot"), mt("ext.k100"), mt("ext.full")]}
            rows={dims.map((d) => [
              words(c[d].label),
              f3(c[d].methods.zero_shot?.["0"]?.ap.mean),
              f3(c[d].methods.head_update?.["100"]?.ap.mean),
              f3(c[d].full_retrain_upper_bound.ap),
            ])}
          />
        </CardContent>
      </Card>
      <div className={styles.cardPair}>
        <Card>
          <CardHeader>
            <CardTitle>{mt("ext.f1Title")}</CardTitle>
            <CardDescription>
              {mt("ext.f1Hint", { label: words(sub?.label ?? "") })}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <DetailTable
              head={[mt("ext.k"), mt("ext.plain"), mt("ext.balanced"), mt("ext.oldMacro")]}
              rows={KS.map((k) => [
                k,
                f3(sub?.methods.head_update?.[k]?.f1.mean),
                f3(balanced[k]?.f1.mean),
                f3(balanced[k]?.old_macro.mean),
              ])}
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{mt("ext.discoveryTitle")}</CardTitle>
            <CardDescription>
              {mt("ext.discoveryHint", { n: p8.discovery_real_clusters })}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <DetailTable
              head={[
                mt("ext.hidden"),
                mt("ext.clusters"),
                mt("ext.purity"),
                mt("ext.recall"),
                mt("ext.size"),
              ]}
              rows={Object.values(p8.discovery_simulated).map((s) => [
                words(s.label),
                count(s.clusters),
                f3(s.best_cluster.purity),
                f3(s.best_cluster.recall),
                count(s.best_cluster.size),
              ])}
            />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

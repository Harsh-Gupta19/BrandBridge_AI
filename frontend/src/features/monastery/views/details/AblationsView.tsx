import { LineChart } from "../../components/LineChart";
import { f3, interval, percent, signed, words } from "../../data/format";
import type { LearningCurve, Phase6Detail } from "../../data/types";
import { mt } from "../../strings";
import { DetailTable } from "./DetailTable";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

import styles from "../views.module.scss";

const C_ABLATIONS = ["tags_off", "boilerplate_off", "len512"];

// Ablations (significant effects only), error analysis, the intra-rater recheck and the learning curve.
export function AblationsView({ p6, curve }: { p6: Phase6Detail; curve?: LearningCurve | null }) {
  const bSignificant = Object.entries(p6.input_ablations_B).flatMap(([dim, abl]) =>
    Object.entries(abl)
      .filter(([, d]) => d.significant)
      .map(([name, d]) => [words(dim), words(name), `${signed(d.diff)} ${interval(d.ci95, true)}`]),
  );
  const cRows = Object.entries(p6.c_ablations.heads)
    .map(([dim, abl]) => [
      words(dim),
      ...C_ABLATIONS.map((a) => (abl[a]?.significant ? abl[a].text : "—")),
    ])
    .filter((r) => r.slice(1).some((c) => c !== "—"));
  const codes = Object.entries(p6.error_codes.codes).filter(([, c]) => c.total > 0);
  const rc = p6.recheck_agreement;
  return (
    <div className={styles.view}>
      <Card>
        <CardHeader>
          <CardTitle>{mt("abl.cTitle")}</CardTitle>
          <CardDescription>{mt("abl.cHint")}</CardDescription>
        </CardHeader>
        <CardContent>
          <DetailTable
            head={[
              mt("common.dimension"),
              mt("abl.tagsOff"),
              mt("abl.boilerplateOff"),
              mt("abl.len512"),
            ]}
            rows={cRows}
          />
        </CardContent>
      </Card>
      <div className={styles.cardPair}>
        <Card>
          <CardHeader>
            <CardTitle>{mt("abl.bTitle")}</CardTitle>
            <CardDescription>{mt("abl.bHint", { n: bSignificant.length })}</CardDescription>
          </CardHeader>
          <CardContent className={styles.scrollBox}>
            <DetailTable
              head={[mt("common.dimension"), mt("abl.change"), mt("abl.delta")]}
              rows={bSignificant}
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{mt("abl.errorsTitle")}</CardTitle>
            <CardDescription>
              {mt("abl.errorsHint", { rows: p6.error_codes.rows_coded })}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <DetailTable
              head={[mt("abl.code"), mt("abl.rows")]}
              rows={codes.map(([code, c]) => [`${code}: ${c.meaning}`, c.total])}
            />
            <DetailTable
              head={[mt("common.dimension"), mt("abl.g1"), mt("abl.observed"), mt("abl.ifRight")]}
              rows={Object.entries(p6.noise).map(([dim, n]) => [
                `${words(dim)} (${n.system})`,
                `${n.g1_rows} / ${n.sample_rows}`,
                f3(n.observed_post_accuracy),
                f3(n.adjusted_post_accuracy),
              ])}
            />
          </CardContent>
        </Card>
      </div>
      <div className={styles.cardPair}>
        <Card>
          <CardHeader>
            <CardTitle>{mt("abl.recheckTitle")}</CardTitle>
            <CardDescription>{mt("abl.recheckHint", { n: rc?.items ?? 0 })}</CardDescription>
          </CardHeader>
          <CardContent>
            {rc ? (
              <DetailTable
                head={[mt("abl.measure"), mt("abl.agreement"), "κ"]}
                rows={[
                  [
                    mt("abl.primaryCode"),
                    `${percent(rc.primary_code.agreement, 0)} ${interval(rc.primary_code.agreement_ci95)}`,
                    `${f3(rc.primary_code.kappa)} ${interval(rc.primary_code.kappa_ci95)}`,
                  ],
                  [
                    mt("abl.g1VsNot"),
                    `${percent(rc.g1_vs_not_g1.agreement, 0)} ${interval(rc.g1_vs_not_g1.agreement_ci95)}`,
                    `${f3(rc.g1_vs_not_g1.kappa)} ${interval(rc.g1_vs_not_g1.kappa_ci95)}`,
                  ],
                ]}
              />
            ) : (
              <p className={styles.cardNote}>{mt("abl.noRecheck")}</p>
            )}
          </CardContent>
        </Card>
        {curve && (
          <Card>
            <CardHeader>
              <CardTitle>{mt("abl.curveTitle")}</CardTitle>
              <CardDescription>{mt("abl.curveHint", { system: curve.system })}</CardDescription>
            </CardHeader>
            <CardContent className={styles.chartRow}>
              <LineChart
                label={mt("abl.curveTitle")}
                x={curve.points.map((p) => percent(p.train_fraction, 0))}
                yMin={0.4}
                yMax={0.9}
                yTicks={[0.4, 0.5, 0.6, 0.7, 0.8, 0.9]}
                series={[
                  {
                    name: mt("abl.mean"),
                    values: curve.points.map((p) => p.mean_primary),
                    emphasis: true,
                  },
                  ...Object.keys(curve.points[0]?.heads ?? {}).map((h) => ({
                    name: words(h),
                    values: curve.points.map((p) => p.heads[h]?.value ?? null),
                    dashed: true,
                  })),
                ]}
              />
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}

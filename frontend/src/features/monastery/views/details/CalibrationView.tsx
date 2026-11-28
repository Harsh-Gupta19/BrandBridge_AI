import { f3, words } from "../../data/format";
import type { CalibrationDetail } from "../../data/types";
import { mt } from "../../strings";
import { DetailTable } from "./DetailTable";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

import styles from "../views.module.scss";

interface CalibrationViewProps {
  chosen: Record<string, string>; // dimension -> selected system
  calibration: Record<string, Record<string, CalibrationDetail>>;
  commercialModes: Record<string, Record<string, number>>;
}

/** The calibration row of the selected system (tags and formats have none: they use D141). */
function pick(byDim: Record<string, CalibrationDetail>, system: string) {
  return byDim[system];
}

// Rules, calibration and abstain for the selected systems (validation).
export function CalibrationView({ chosen, calibration, commercialModes }: CalibrationViewProps) {
  const rows = Object.entries(calibration)
    .map(([dim, byDim]) => [dim, chosen[dim], pick(byDim, chosen[dim] ?? "")] as const)
    .filter(([, sys, c]) => sys && c);
  return (
    <div className={styles.view}>
      <Card>
        <CardHeader>
          <CardTitle>{mt("cal.title")}</CardTitle>
          <CardDescription>{mt("cal.hint")}</CardDescription>
        </CardHeader>
        <CardContent>
          <DetailTable
            head={[
              mt("common.dimension"),
              mt("common.system"),
              "T",
              mt("cal.ece"),
              "τ",
              mt("cal.coverage"),
              mt("cal.errorAll"),
              mt("cal.errorKept"),
            ]}
            rows={rows.map(([dim, sys, c]) => [
              words(dim),
              sys,
              f3(c!.temperature),
              `${f3(c!.ece_before)} → ${f3(c!.ece_after)}`,
              f3(c!.tau),
              f3(c!.at_tau.coverage),
              f3(c!.at_tau.risk_all),
              f3(c!.at_tau.risk_covered),
            ])}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{mt("cal.rulesTitle")}</CardTitle>
          <CardDescription>{mt("cal.rulesHint")}</CardDescription>
        </CardHeader>
        <CardContent>
          <DetailTable
            head={[mt("common.system"), mt("cal.m1"), mt("cal.m2"), mt("cal.m3"), mt("cal.m4")]}
            rows={Object.entries(commercialModes).map(([sys, m]) => [
              sys,
              f3(m.M1),
              f3(m.M2),
              f3(m.M3),
              f3(m.M4),
            ])}
          />
        </CardContent>
      </Card>
    </div>
  );
}

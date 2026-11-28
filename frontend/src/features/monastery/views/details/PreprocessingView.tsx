import { count, percent } from "../../data/format";
import type { Phase2Detail } from "../../data/types";
import { mt } from "../../strings";
import { DetailTable } from "./DetailTable";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

import styles from "../views.module.scss";

// Preprocessing (preprocess_v2): hand check, what is cut at each length, which signals survive.
export function PreprocessingView({ p2 }: { p2: Phase2Detail }) {
  return (
    <div className={styles.view}>
      <div className={styles.cardGrid}>
        <Card>
          <CardHeader>
            <CardDescription>{mt("prep.handCheck")}</CardDescription>
            <CardTitle className={styles.bigNumber}>
              {p2.hand_check.ok} / {p2.hand_check.posts}
            </CardTitle>
          </CardHeader>
          <CardContent className={styles.cardNote}>
            {mt("prep.handCheckNote", { yt: p2.hand_check.youtube, ig: p2.hand_check.instagram })}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardDescription>{mt("prep.linkCoverage")}</CardDescription>
            <CardTitle className={styles.bigNumber}>{percent(p2.typed_link_coverage)}</CardTitle>
          </CardHeader>
          <CardContent className={styles.cardNote}>{mt("prep.linkCoverageNote")}</CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardDescription>{mt("prep.gate")}</CardDescription>
            <CardTitle className={styles.bigNumber}>
              {count(p2.gate_unclear.posts)} / {count(p2.gate_unclear.of)}
            </CardTitle>
          </CardHeader>
          <CardContent className={styles.cardNote}>{mt("prep.gateNote")}</CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>{mt("prep.truncation")}</CardTitle>
          <CardDescription>{mt("prep.truncationHint")}</CardDescription>
        </CardHeader>
        <CardContent>
          <DetailTable
            head={[
              mt("prep.platformSplit"),
              mt("common.posts"),
              mt("prep.bodyTokens"),
              "128",
              "256",
              "512",
            ]}
            rows={p2.truncation.map((t) => [
              `${t.platform} · ${t.split}`,
              count(t.posts),
              t.body_tokens_median_p90,
              t.truncated_128,
              t.truncated_256,
              t.truncated_512,
            ])}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{mt("prep.signal")}</CardTitle>
          <CardDescription>
            {mt("prep.signalHint", {
              before: p2.youtube_affiliate_signal_at_256_before_links_section,
            })}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <DetailTable
            head={[
              mt("prep.platformLabel"),
              mt("common.posts"),
              mt("prep.inFeatures"),
              "128",
              "256",
              "512",
            ]}
            rows={p2.signal_in_model_input.map((s) => [
              `${s.platform} · ${s.label}`,
              count(s.posts),
              s.signal_in_features,
              s.in_input_128,
              s.in_input_256,
              s.in_input_512,
            ])}
          />
        </CardContent>
      </Card>
    </div>
  );
}

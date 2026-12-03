import { ArrowRight } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";

import { GainChart } from "../../components/GainChart";
import { StoryLine } from "../../components/StoryLine";
import { experimentCard } from "../../data/catalog";
import { interval, signed } from "../../data/format";
import { loadMatchingV3 } from "../../data/matchingSnapshots";
import type { Estimate, MatchingSnapshotV3, V3Question } from "../../data/matchingTypes";
import { QUESTIONS, hyNp, testGain } from "../../data/matchingV3";
import { routeHash } from "../../data/routes";
import { mt, type MonasteryKey } from "../../strings";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";

import step from "../matching/StepContent.module.scss";
import styles from "./Final.module.scss";

const Q_LABEL: Record<V3Question, MonasteryKey> = {
  content_fit: "m3.qContent",
  brand_overall: "m3.qBrand",
  creator_accept: "m3.qCreator",
};

function gain(e: Estimate | undefined) {
  return e ? `${signed(e.mean)} ${interval(e.ci95, true)}` : "—";
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={step.block}>
      <h3 className={step.blockTitle}>{title}</h3>
      {children}
    </section>
  );
}

/** The Final choice (design brief §5): HY + the no-posts fix, AWARENESS first. Aggregates only. */
export function FinalChoice() {
  const card = experimentCard("final");
  const [s, setS] = useState<MatchingSnapshotV3 | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    setError(null);
    loadMatchingV3()
      .then((x) => live && setS(x))
      .catch((e: Error) => live && setError(e));
    return () => {
      live = false;
    };
  }, [attempt]);

  return (
    <div className={styles.root}>
      <StoryLine current="final" />
      <header className={styles.header}>
        <h2 className={styles.title}>{mt(card.title)}</h2>
        <p className={styles.question}>{mt(card.question)}</p>
      </header>
      {error && (
        <ErrorScreen
          error={error}
          title={mt("matching.loadFailed")}
          onRetry={() => setAttempt((a) => a + 1)}
        />
      )}
      {!error && !s && <PageLoader label={mt("matching.loading")} />}
      {s && <Body s={s} />}
    </div>
  );
}

function Body({ s }: { s: MatchingSnapshotV3 }) {
  const w = s.arm_weights;
  const h = s.hy_np_validation;
  const word = (ok: boolean | undefined, yes: MonasteryKey, no: MonasteryKey) => mt(ok ? yes : no);
  const steps = [1, 2, 3, 4, 5, 6, 7, 8].map((i) => `final.step${i}` as MonasteryKey);
  return (
    <>
      <p className={step.lead}>{mt("final.lead")}</p>

      <Block title={mt("final.formulaTitle")}>
        {w ? (
          <>
            <p className={styles.formula}>
              {mt("final.formulaBrand", {
                b0: w.hy.b0_brand_share.toFixed(2),
                ca: w.hy.ca_share.toFixed(2),
              })}
            </p>
            <p className={styles.formula}>{mt("final.formulaCreator", { gate: w.creator_gate })}</p>
            <p className={step.text}>{mt("final.formulaNoPosts", { neutral: w.neutral_ca })}</p>
            <p className={step.note}>
              {mt("final.formulaWeights", {
                weights: Object.entries(w.ca_components)
                  .map(([k, v]) => `${k} ${v.toFixed(2)}`)
                  .join(", "),
              })}
            </p>
          </>
        ) : (
          <p className={step.note}>{mt("final.weightsMissing")}</p>
        )}
      </Block>

      <Block title={mt("final.evidenceTitle")}>
        <ul className={step.list}>
          <li>
            {mt("final.evidence1", {
              cf2: gain(testGain(s, "CF2", "A", "content_fit")),
              test: s.judge_labels.campaigns.test,
              judgeB: word(s.selection.judge_b_rules_1_2_on_test, "final.holds", "final.fails"),
            })}
          </li>
          <li>
            {mt("final.evidence2", {
              rules: word(
                s.validation.rules.HY?.passed && s.phase7_test.rules.HY?.passed,
                "final.passes",
                "final.fails",
              ),
              creator: gain(testGain(s, "HY", "A", "creator_accept")),
            })}
          </li>
          {h && <li>{mt("final.evidence3", { campaigns: h.campaigns })}</li>}
        </ul>
        {h && (
          <GainChart
            title={mt("final.chartTitle")}
            joiner=" / "
            series={[
              { key: "A", label: mt("m3.seriesA"), tone: "primary" },
              { key: "B", label: mt("m3.seriesB"), tone: "muted" },
            ]}
            rows={QUESTIONS.map((q) => {
              const a = hyNp(s, "A", q)?.hynp_vs_b0;
              const b = hyNp(s, "B", q)?.hynp_vs_b0;
              const values: Record<string, { mean: number; ci: [number, number] }> = {};
              if (a) values.A = { mean: a.mean, ci: a.ci95 };
              if (b) values.B = { mean: b.mean, ci: b.ci95 };
              return { label: mt(Q_LABEL[q]), values };
            })}
          />
        )}
        <p className={step.note}>{mt("final.evidence4")}</p>
      </Block>

      <Block title={mt("final.notProvenTitle")}>
        <ul className={step.list}>
          <li>
            {mt("final.notProven1", {
              sales: s.judge_labels.objectives.test.SALES ?? "—",
              cf2Sales: gain(testGain(s, "CF2", "A", "content_fit", "objective:SALES")),
            })}
          </li>
          <li>{mt("final.notProven2")}</li>
          <li>{mt("final.notProven3")}</li>
        </ul>
      </Block>

      <Block title={mt("final.statusTitle")}>
        <p className={step.text}>{mt("final.status")}</p>
        <p className={step.barGroupTitle}>{mt("final.checklistTitle")}</p>
        <ol className={step.numbered}>
          {steps.map((k) => (
            <li key={k}>{mt(k)}</li>
          ))}
        </ol>
        <p className={step.source}>{mt("final.statusSource")}</p>
      </Block>

      <a href={routeHash({ kind: "try" })} className={step.nextLink}>
        {mt("final.tryLink")}
        <ArrowRight className={step.cardIcon} aria-hidden />
      </a>
    </>
  );
}

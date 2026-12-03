import { Eye, Scale, Users } from "lucide-react";
import type { ReactNode } from "react";

import { GainChart } from "../../components/GainChart";
import { MetricBar } from "../../components/MetricBar";
import { StepDiagram } from "../../components/StepDiagram";
import { count, f3, interval, signed } from "../../data/format";
import {
  budgetResult,
  dimensionF1,
  step,
  testSlices,
  tournament,
  validationLabels,
  type Dimension,
} from "../../data/matchingV2";
import { loadMatchingV2 } from "../../data/matchingSnapshots";
import type { MatchingSnapshotV2 } from "../../data/matchingTypes";
import type { MatchingStep } from "../../data/routes";
import { mt, type MonasteryKey } from "../../strings";
import { MatchingExperiment } from "./MatchingExperiment";

import styles from "./StepContent.module.scss";

/** Matching v2: content signals from creators' posts (final_report.md, snapshot v2). */
export function MatchingV2({ step }: { step: MatchingStep }) {
  return (
    <MatchingExperiment id="matching-v2" step={step} load={loadMatchingV2} render={renderStep} />
  );
}

function renderStep(current: MatchingStep, s: MatchingSnapshotV2) {
  switch (current) {
    case "question":
      return <Question />;
    case "design":
      return <Design s={s} />;
    case "results":
      return <Results s={s} />;
    case "examples":
      return <Examples s={s} />;
    case "lessons":
      return <Lessons s={s} />;
  }
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={styles.block}>
      <h3 className={styles.blockTitle}>{title}</h3>
      {children}
    </section>
  );
}

/** A gain with its interval: "+0.023 [+0.002, +0.045]". */
function gain(mean: number, ci: [number, number]) {
  return `${signed(mean)} ${interval(ci, true)}`;
}

function Question() {
  return (
    <>
      <p className={styles.lead}>{mt("m2.questionLead")}</p>
      <Block title={mt("m2.openTitle")}>
        <ul className={styles.list}>
          {(["m2.open1", "m2.open2", "m2.open3"] as const).map((k) => (
            <li key={k}>{mt(k)}</li>
          ))}
        </ul>
      </Block>
      <Block title={mt("m2.askedTitle")}>
        <ul className={styles.list}>
          {(["m2.rq1", "m2.rq2", "m2.rq3", "m2.rq4", "m2.rq5"] as const).map((k) => (
            <li key={k}>{mt(k)}</li>
          ))}
        </ul>
      </Block>
    </>
  );
}

const SIGNALS = ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "S10"] as const;
const ARMS = [
  "m2.armB0",
  "m2.armB1",
  "m2.armV1",
  "m2.armC",
  "m2.armV2a",
  "m2.armV2b",
  "m2.armV3",
  "m2.armG",
] as const;

function Design({ s }: { s: MatchingSnapshotV2 }) {
  const threshold = s.questions.RQ1.gate_1.threshold;
  const dropped = s.selection.strongest_rejected.dropped_signals;
  const sides = s.gates.gate_2.decision.sides;
  const phases = (["m2.phase1", "m2.phase2", "m2.phase3", "m2.phase4", "m2.phase5"] as const).map(
    (k) => mt(k),
  );
  return (
    <>
      <p className={styles.lead}>{mt("m2.designLead", { campaigns: s.questions.RQ1.campaigns })}</p>
      <Block title={mt("m2.phasesTitle")}>
        <StepDiagram steps={phases} label={mt("m2.phasesTitle")} />
      </Block>
      <div className={styles.twoColumns}>
        <Block title={mt("m2.signalsTitle")}>
          <p className={styles.note}>{mt("m2.signalsNote", { threshold })}</p>
          <ul className={styles.findings}>
            {SIGNALS.map((id) => (
              <li key={id} className={styles.signal}>
                <span className={styles.text}>{mt(`m2.${id.toLowerCase()}` as MonasteryKey)}</span>
                <span className={dropped[id] ? styles.tagDefect : styles.tagKept}>
                  {dropped[id] ? `${mt("m2.sDropped")} · ${dropped[id]}` : mt("m2.sKept")}
                </span>
              </li>
            ))}
          </ul>
        </Block>
        <Block title={mt("m2.armsTitle")}>
          <ul className={styles.list}>
            {ARMS.map((k) => (
              <li key={k}>{mt(k)}</li>
            ))}
          </ul>
        </Block>
      </div>
      <Block title={mt("m2.gatesTitle")}>
        <ol className={styles.numbered}>
          <li>{mt("m2.gate1", { threshold })}</li>
          <li>
            {mt("m2.gate2", {
              brand: f3(sides.brand.kappa),
              brandBar: sides.brand.threshold,
              creator: f3(sides.creator.kappa),
              creatorBar: sides.creator.threshold,
            })}
          </li>
          <li>{mt("m2.gate3")}</li>
        </ol>
        <p className={styles.note}>{mt("m2.judgesNote")}</p>
      </Block>
      <Block title={mt("m2.ruleTitle")}>
        <p className={styles.text}>{mt("m2.rule")}</p>
      </Block>
    </>
  );
}

const DIM_KEY: Record<Dimension, MonasteryKey> = {
  subcategories: "m2.dimSubcategories",
  subject_tags: "m2.dimSubjectTags",
  editorial_formats: "m2.dimEditorialFormats",
  intent: "m2.dimIntent",
  commercial_intent: "m2.dimCommercialIntent",
  language_groups: "m2.dimLanguageGroups",
};

const TEST_KEY: Record<string, MonasteryKey> = {
  all: "m2.testAll",
  gold: "m2.testGold",
  nonGold: "m2.testNonGold",
  human: "m2.testHuman",
};

function Results({ s }: { s: MatchingSnapshotV2 }) {
  const threshold = s.questions.RQ1.gate_1.threshold;
  const steps = tournament(s);
  const budget = budgetResult(s);
  const p8 = s.phase8_test;
  return (
    <>
      <p className={styles.lead}>{mt("m2.resultsLead")}</p>

      <Block title={mt("m2.f1Title")}>
        <p className={styles.note}>{mt("m2.f1Note", { threshold })}</p>
        <div className={styles.barGroup}>
          {dimensionF1(s).map((d) => (
            <div key={d.dim} className={styles.barGroup}>
              <p className={styles.barLabel}>
                {mt(DIM_KEY[d.dim])} · {mt(d.kept ? "m2.sKept" : "m2.sDropped")}
              </p>
              <MetricBar
                value={d.f1}
                ci={d.ci}
                threshold={threshold}
                label={mt(DIM_KEY[d.dim])}
                emphasis={d.kept}
                muted={!d.kept}
              />
            </div>
          ))}
        </div>
      </Block>

      <Block title={mt("m2.tournamentTitle")}>
        <p className={styles.note}>
          {mt("m2.tournamentNote", { labels: count(validationLabels(s) ?? 0) })}
        </p>
        <GainChart
          title={mt("m2.tournamentTitle")}
          series={[{ key: "val", label: mt("m2.seriesValidation"), tone: "primary" }]}
          rows={steps.map((t) => ({
            label: t.step,
            values: { val: { mean: t.diff_mutual.mean, ci: t.diff_mutual.ci95 } },
          }))}
        />
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>{mt("m2.armsTitle")}</th>
                <th className={styles.num}>{mt("m2.colV4")}</th>
                <th className={styles.num}>{mt("m2.colV5")}</th>
                <th className={styles.num}>{mt("m2.colPool")}</th>
                <th>{mt("m2.colRule")}</th>
              </tr>
            </thead>
            <tbody>
              {steps.map((t) => (
                <tr key={t.step}>
                  <td className={styles.code}>{t.step}</td>
                  {(["v4", "v5", "pool"] as const).map((src) => (
                    <td
                      key={src}
                      className={t.per_source_b_minus_a[src] < 0 ? styles.numNegative : styles.num}
                    >
                      {signed(t.per_source_b_minus_a[src], 4)}
                    </td>
                  ))}
                  <td>{t.adopted ? s.questions.RQ3_RQ4_tournament.final : mt("m2.ruleNo")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Block>

      <Block title={mt("m2.testTitle")}>
        <p className={styles.note}>{mt("m2.testNote", { model: p8.model, pairs: p8.pairs })}</p>
        <GainChart
          title={mt("m2.testTitle")}
          series={[{ key: "test", label: mt("m2.seriesTest"), tone: "primary" }]}
          rows={testSlices(s).map(({ key, slice }) => ({
            label: `${mt(TEST_KEY[key])} (${slice.campaigns})`,
            values: {
              test: {
                mean: slice.V2a_minus_B0.ndcg_mutual.mean,
                ci: slice.V2a_minus_B0.ndcg_mutual.ci95,
              },
            },
          }))}
        />
      </Block>

      <Block title={mt("m2.budgetTitle")}>
        {budget ? (
          <p className={styles.text}>
            {mt("m2.budget", {
              all: gain(budget.all.mean, budget.all.ci),
              present: gain(budget.present.mean, budget.present.ci),
              creatorAll: signed(budget.creatorAll),
              creatorPresent: signed(budget.creatorPresent),
              v1: gain(budget.v1.mean, budget.v1.ci),
            })}
          </p>
        ) : (
          <p className={styles.note}>{mt("m2.budgetMissing")}</p>
        )}
        <p className={styles.source}>{mt("m2.budgetSource")}</p>
      </Block>
    </>
  );
}

function Examples({ s }: { s: MatchingSnapshotV2 }) {
  const control = s.questions.RQ2.control_content_effect;
  const v2a = step(s, "V2a");
  const items: { title: MonasteryKey; text: string; Icon: typeof Eye }[] = [
    {
      title: "m2.ex1Title",
      text: mt("m2.ex1", {
        brand: signed(control.brand.mean_difference_b_minus_a, 2),
        creator: signed(control.creator.mean_difference_b_minus_a, 2),
      }),
      Icon: Eye,
    },
    {
      title: "m2.ex2Title",
      text: v2a
        ? mt("m2.ex2", {
            gain: signed(v2a.diff_mutual.mean),
            v4: signed(v2a.per_source_b_minus_a.v4, 4),
          })
        : "",
      Icon: Scale,
    },
    { title: "m2.ex3Title", text: mt("m2.ex3"), Icon: Users },
  ];
  return (
    <>
      <p className={styles.lead}>{mt("m2.examplesLead")}</p>
      <div className={styles.cards}>
        {items.map(({ title, text, Icon }) => (
          <article key={title} className={styles.card}>
            <h3 className={styles.cardTitle}>
              <Icon className={styles.cardIcon} aria-hidden />
              {mt(title)}
            </h3>
            <p className={styles.text}>{text}</p>
          </article>
        ))}
      </div>
    </>
  );
}

function Lessons({ s }: { s: MatchingSnapshotV2 }) {
  const v3 = s.questions.V3_on_V2a.vs_V2a;
  const sep = s.questions.RQ3_RQ4_tournament.separation_s8_s9.V2a;
  const sim = s.questions.ablations_on_V2a.without_similarity?.diff_mutual;
  const v2a = step(s, "V2a");
  const lessons: { title: MonasteryKey; text: string; v3: MonasteryKey }[] = [
    {
      title: "m2.lesson1Title",
      text: mt("m2.lesson1", {
        diff: gain(v3.diff_mutual.mean, v3.diff_mutual.ci95),
        creator: signed(v3.diff_creator.mean),
      }),
      v3: "m2.lesson1v3",
    },
    { title: "m2.lesson2Title", text: mt("m2.lesson2"), v3: "m2.lesson2v3" },
    {
      title: "m2.lesson3Title",
      text: mt("m2.lesson3", {
        s8: f3(sep?.S8?.auc),
        s9: f3(sep?.S9?.auc),
        drop: sim ? gain(sim.mean, sim.ci95) : "—",
      }),
      v3: "m2.lesson3v3",
    },
    {
      title: "m2.lesson4Title",
      text: v2a
        ? mt("m2.lesson4", {
            gain: signed(v2a.diff_mutual.mean),
            v4: signed(v2a.per_source_b_minus_a.v4, 4),
          })
        : "",
      v3: "m2.lesson4v3",
    },
    { title: "m2.lesson5Title", text: mt("m2.lesson5"), v3: "m2.lesson5v3" },
    { title: "m2.lesson6Title", text: mt("m2.lesson6"), v3: "m2.lesson6v3" },
  ];
  return (
    <>
      <p className={styles.lead}>{mt("m2.lessonsLead")}</p>
      <div className={styles.twoColumns}>
        {lessons.map((l) => (
          <Block key={l.title} title={mt(l.title)}>
            <p className={styles.text}>{l.text}</p>
            <aside className={styles.status}>
              <p className={styles.statusTitle}>{mt("m2.shaped")}</p>
              <p className={styles.text}>{mt(l.v3)}</p>
            </aside>
          </Block>
        ))}
      </div>
    </>
  );
}

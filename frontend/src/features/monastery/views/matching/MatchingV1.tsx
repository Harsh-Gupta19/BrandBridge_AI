import { AlertTriangle, Lightbulb, SearchX } from "lucide-react";
import type { ReactNode } from "react";

import { GainChart } from "../../components/GainChart";
import { MetricBar } from "../../components/MetricBar";
import { StepDiagram } from "../../components/StepDiagram";
import { count, f3, interval } from "../../data/format";
import {
  agreement,
  candidateGains,
  labelSources,
  otherSources,
  testSummary,
} from "../../data/matchingV1";
import { loadMatchingV1 } from "../../data/matchingSnapshots";
import type { MatchingSnapshotV1 } from "../../data/matchingTypes";
import type { MatchingStep } from "../../data/routes";
import { mt, type MonasteryKey } from "../../strings";
import { MatchingExperiment } from "./MatchingExperiment";

import styles from "./StepContent.module.scss";

/** Matching v1: the test bench, AI labels vs the one-time human test (final_report.md, snapshot v1). */
export function MatchingV1({ step }: { step: MatchingStep }) {
  return (
    <MatchingExperiment id="matching-v1" step={step} load={loadMatchingV1} render={renderStep} />
  );
}

function renderStep(step: MatchingStep, s: MatchingSnapshotV1) {
  switch (step) {
    case "question":
      return <Question />;
    case "design":
      return <Design s={s} />;
    case "results":
      return <Results s={s} />;
    case "examples":
      return <Examples />;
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

function Question() {
  return (
    <>
      <p className={styles.lead}>{mt("m1.questionLead")}</p>
      <div className={styles.twoColumns}>
        <Block title={mt("m1.todayTitle")}>
          <p className={styles.text}>{mt("m1.today")}</p>
        </Block>
        <Block title={mt("m1.whyTitle")}>
          <p className={styles.text}>{mt("m1.why")}</p>
        </Block>
      </div>
      <Block title={mt("m1.askedTitle")}>
        <ul className={styles.list}>
          {(["m1.asked1", "m1.asked2", "m1.asked3", "m1.asked4"] as const).map((k) => (
            <li key={k}>{mt(k)}</li>
          ))}
        </ul>
      </Block>
    </>
  );
}

function Design({ s }: { s: MatchingSnapshotV1 }) {
  const phases = (["m1.phase1", "m1.phase2", "m1.phase3", "m1.phase4", "m1.phase5"] as const).map(
    (k) => mt(k),
  );
  return (
    <>
      <p className={styles.lead}>{mt("m1.designLead")}</p>
      <Block title={mt("m1.phasesTitle")}>
        <StepDiagram steps={phases} label={mt("m1.phasesTitle")} />
      </Block>
      <Block title={mt("m1.labelsTitle")}>
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>{mt("m1.colSplit")}</th>
                <th>{mt("m1.colSource")}</th>
                <th className={styles.num}>{mt("m1.colPairs")}</th>
                <th className={styles.num}>{mt("m1.colCampaigns")}</th>
                <th className={styles.num}>{mt("m1.colMutual")}</th>
              </tr>
            </thead>
            <tbody>
              {labelSources(s).map((r) => (
                <tr key={`${r.split}-${r.label_source}`}>
                  <td>{r.split}</td>
                  <td className={styles.code}>{r.label_source}</td>
                  <td className={styles.num}>{count(r.pairs)}</td>
                  <td className={styles.num}>{count(r.campaigns)}</td>
                  <td className={styles.num}>{count(r.mutual_positive_pairs)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className={styles.note}>{mt("m1.labelsNote")}</p>
        {otherSources(s).length > 0 && (
          <p className={styles.source}>
            {mt("m1.otherSources", {
              sources: otherSources(s)
                .map((r) => `${r.label_source} (${count(r.pairs)} ${r.split})`)
                .join(", "),
            })}
          </p>
        )}
      </Block>
      <div className={styles.twoColumns}>
        <Block title={mt("m1.metricTitle")}>
          <p className={styles.text}>{mt("m1.metric")}</p>
        </Block>
        <Block title={mt("m1.ruleTitle")}>
          <ol className={styles.numbered}>
            {(["m1.rule1", "m1.rule2", "m1.rule3"] as const).map((k) => (
              <li key={k}>{mt(k)}</li>
            ))}
          </ol>
          <p className={styles.note}>{mt("m1.ruleElse")}</p>
        </Block>
      </div>
    </>
  );
}

function Results({ s }: { s: MatchingSnapshotV1 }) {
  const gains = candidateGains(s);
  const agree = agreement(s);
  const t = testSummary(s);
  return (
    <>
      <p className={styles.lead}>{mt("m1.resultsLead")}</p>
      <Block title={mt("m1.gainsTitle")}>
        <p className={styles.note}>{mt("m1.gainsNote")}</p>
        <GainChart
          title={mt("m1.gainsTitle")}
          series={[
            { key: "ai", label: mt("m1.seriesAi"), tone: "muted" },
            { key: "human", label: mt("m1.seriesHuman"), tone: "primary" },
          ]}
          rows={gains.map((g) => ({
            label: g.name,
            values: {
              ai: { mean: g.validation.mean, ci: g.validation.ci95 },
              human: { mean: g.test.mean, ci: g.test.ci95 },
            },
          }))}
        />
      </Block>
      {t.selected && t.selectedSingle && (
        <Block title={mt("m1.testTitle")}>
          <p className={styles.text}>
            {mt("m1.testLine", {
              selected: `${f3(t.selected.mean)} ${interval(t.selected.ci95)}`,
              random: f3(t.random.mean),
              single: f3(t.selectedSingle.mean),
              ceiling: `${f3(t.ceiling.mean)} ${interval(t.ceiling.ci95)}`,
            })}
          </p>
        </Block>
      )}
      <Block title={mt("m1.agreementTitle")}>
        {agree.length === 0 ? (
          <p className={styles.note}>{mt("m1.agreementMissing")}</p>
        ) : (
          <>
            <p className={styles.note}>{mt("m1.agreementNote")}</p>
            <div className={styles.twoColumns}>
              {agree.map((a) => (
                <div key={a.side} className={styles.barGroup}>
                  <p className={styles.barGroupTitle}>
                    {mt(a.side === "brand" ? "m1.brandSide" : "m1.creatorSide")}
                  </p>
                  <p className={styles.barLabel}>{mt("m1.humans")}</p>
                  <MetricBar
                    value={a.humans.value}
                    ci={a.humans.ci}
                    label={mt("m1.humans")}
                    emphasis
                  />
                  <p className={styles.barLabel}>{mt("m1.judge")}</p>
                  <MetricBar value={a.judge.value} ci={a.judge.ci} label={mt("m1.judge")} muted />
                </div>
              ))}
            </div>
            <p className={styles.source}>{mt("matching.source", { source: "decision M15" })}</p>
          </>
        )}
      </Block>
    </>
  );
}

function Examples() {
  const items: { title: MonasteryKey; text: MonasteryKey; Icon: typeof Lightbulb }[] = [
    { title: "m1.ex1Title", text: "m1.ex1", Icon: SearchX },
    { title: "m1.ex2Title", text: "m1.ex2", Icon: Lightbulb },
    { title: "m1.ex3Title", text: "m1.ex3", Icon: AlertTriangle },
  ];
  return (
    <>
      <p className={styles.lead}>{mt("m1.examplesLead")}</p>
      <div className={styles.cards}>
        {items.map(({ title, text, Icon }) => (
          <article key={title} className={styles.card}>
            <h3 className={styles.cardTitle}>
              <Icon className={styles.cardIcon} aria-hidden />
              {mt(title)}
            </h3>
            <p className={styles.text}>{mt(text)}</p>
          </article>
        ))}
      </div>
    </>
  );
}

function Lessons({ s }: { s: MatchingSnapshotV1 }) {
  return (
    <>
      <p className={styles.lead}>{mt("m1.lessonsLead")}</p>
      <div className={styles.twoColumns}>
        <Block title={mt("m1.lesson1Title")}>
          <p className={styles.text}>{mt("m1.lesson1")}</p>
        </Block>
        <Block title={mt("m1.lesson2Title")}>
          <p className={styles.text}>{mt("m1.lesson2")}</p>
        </Block>
      </div>
      <Block title={mt("m1.carriedTitle")}>
        <ul className={styles.list}>
          {(["m1.carried1", "m1.carried2", "m1.carried3"] as const).map((k) => (
            <li key={k}>{mt(k)}</li>
          ))}
        </ul>
      </Block>
      <Block title={mt("m1.findingsTitle")}>
        <p className={styles.note}>{mt("m1.findingsNote")}</p>
        <aside className={styles.status}>
          <p className={styles.statusTitle}>{mt("m1.statusTitle")}</p>
          <ul className={styles.statusList}>
            <li>{mt("m1.statusD1")}</li>
            <li>{mt("m1.statusD2")}</li>
            <li>{mt("m1.statusOthers")}</li>
          </ul>
        </aside>
        <ul className={styles.findings}>
          {s.production_findings.map((f) => (
            <li key={f.id} className={styles.finding}>
              <span className={f.kind === "defect" ? styles.tagDefect : styles.tagGap}>
                {f.id} · {mt(f.kind === "defect" ? "m1.defect" : "m1.gap")}
              </span>
              <span className={styles.text}>{f.text}</span>
            </li>
          ))}
        </ul>
      </Block>
    </>
  );
}

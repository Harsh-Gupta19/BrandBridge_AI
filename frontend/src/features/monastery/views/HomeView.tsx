import { ArrowRight, Database, FlaskConical } from "lucide-react";

import { DATASET_CARDS, EXPERIMENT_CARDS, type Tone } from "../data/catalog";
import { routeHash } from "../data/routes";
import { mt } from "../strings";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./HomeView.module.scss";

const CHIP: Record<Tone, string> = {
  success: styles.chipSuccess,
  muted: styles.chipMuted,
  warning: styles.chipWarning,
};

/** Monastery's home: the datasets, then the experiments in story order (design §3). */
export function HomeView() {
  return (
    <div className={styles.root}>
      <p className={styles.intro}>{mt("home.intro")}</p>

      <section className={styles.section} aria-labelledby="monastery-datasets">
        <h2 id="monastery-datasets" className={styles.sectionTitle}>
          {mt("home.datasets")}
        </h2>
        <div className={styles.datasetGrid}>
          {DATASET_CARDS.map((d) => (
            <a key={d.id} href={routeHash({ kind: "dataset", id: d.id })} className={styles.card}>
              <span className={styles.cardHead}>
                <Database className={styles.cardIcon} aria-hidden />
                <span className={styles.cardTitle}>{mt(d.title)}</span>
              </span>
              <span className={styles.cardLine}>{mt(d.line)}</span>
              <span className={styles.facts}>{mt(d.facts)}</span>
            </a>
          ))}
        </div>
      </section>

      <section className={styles.section} aria-labelledby="monastery-experiments">
        <h2 id="monastery-experiments" className={styles.sectionTitle}>
          {mt("home.experiments")}
        </h2>
        <ol className={styles.experimentGrid}>
          {EXPERIMENT_CARDS.map((e, i) => (
            <li key={e.id} className={styles.experimentItem}>
              <a
                href={routeHash(e.route)}
                className={mergeClassProp(styles.card, styles.experimentCard)}
              >
                <span className={styles.cardTop}>
                  <span className={styles.step}>{mt("home.step", { n: i + 1 })}</span>
                  <span className={mergeClassProp(styles.chip, CHIP[e.tone])}>{mt(e.status)}</span>
                </span>
                <span className={styles.cardHead}>
                  <FlaskConical className={styles.cardIcon} aria-hidden />
                  <span className={styles.cardTitle}>{mt(e.title)}</span>
                </span>
                <span className={styles.question}>{mt(e.question)}</span>
                <span className={styles.verdict}>{mt(e.verdict)}</span>
                <span className={styles.open}>
                  {mt("home.open")}
                  <ArrowRight className={styles.openIcon} aria-hidden />
                </span>
              </a>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

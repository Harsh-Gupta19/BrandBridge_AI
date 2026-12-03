import { ArrowRight, ShieldCheck } from "lucide-react";

import { DATASET_CARDS } from "../data/catalog";
import { routeHash, type DatasetId } from "../data/routes";
import { mt } from "../strings";

import styles from "./PlaceholderPage.module.scss";

/** A dataset: what it is, its size and splits, and what stays private (design §3). */
export function DatasetView({ id }: { id: DatasetId }) {
  const d = DATASET_CARDS.find((c) => c.id === id) ?? DATASET_CARDS[0];
  return (
    <div className={styles.root}>
      <header className={styles.header}>
        <h2 className={styles.title}>{mt(d.title)}</h2>
        <p className={styles.question}>{mt(d.line)}</p>
        <p className={styles.verdict}>{mt(d.facts)}</p>
      </header>
      <div className={styles.notice}>
        <ShieldCheck className={styles.noticeIcon} aria-hidden />
        <div className={styles.noticeText}>
          <p className={styles.noticeBody}>{mt(d.privacy)}</p>
          {id === "content-v1" ? (
            <a href={routeHash({ kind: "content", section: "data" })} className={styles.action}>
              {mt("datasets.openData")}
              <ArrowRight className={styles.actionIcon} aria-hidden />
            </a>
          ) : (
            <p className={styles.noticeBody}>{mt("datasets.soon")}</p>
          )}
        </div>
      </div>
    </div>
  );
}

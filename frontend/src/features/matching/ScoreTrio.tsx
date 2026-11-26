import { trans } from "@/i18n";

import { score } from "./format";

import styles from "./ScoreTrio.module.scss";

interface ScoreTrioProps {
  brand?: number | null;
  creator: number;
  overall: number;
  /** The creator's own view: the creator's side is "Fit for you", the brand's side is not shown. */
  own?: boolean;
}

/** Sb, Sc and Sr as the API stored them. */
export function ScoreTrio({ brand, creator, overall, own = false }: ScoreTrioProps) {
  return (
    <dl className={styles.scores}>
      <div className={styles.score}>
        <dt>{trans("matching.scores.overall")}</dt>
        <dd className={styles.overall}>{score(overall)}</dd>
      </div>
      {!own && brand != null && (
        <div className={styles.score}>
          <dt>{trans("matching.scores.brand")}</dt>
          <dd>{score(brand)}</dd>
        </div>
      )}
      <div className={styles.score}>
        <dt>{trans(own ? "matching.scores.creatorOwn" : "matching.scores.creator")}</dt>
        <dd>{score(creator)}</dd>
      </div>
    </dl>
  );
}

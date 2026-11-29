import { markParts } from "./searchWords";

import styles from "./Highlight.module.scss";

// A result's text with the searched words marked.
export function Highlight({ text, words }: { text: string; words: string[] }) {
  return (
    <>
      {markParts(text, words).map((part, i) =>
        part.hit ? (
          <mark key={i} className={styles.mark}>
            {part.text}
          </mark>
        ) : (
          <span key={i}>{part.text}</span>
        ),
      )}
    </>
  );
}

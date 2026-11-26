import { Info } from "lucide-react";

import { trans } from "@/i18n";
import type { InfoNote } from "@/services/Matching/types";
import common from "@/common.module.scss";

import styles from "./InfoNotes.module.scss";

/** Notes such as "Creator based outside the target area": information, never a flag. */
export function InfoNotes({ notes }: { notes: InfoNote[] }) {
  if (!notes.length) return null;
  return (
    <ul className={styles.notes} aria-label={trans("matching.information")}>
      {notes.map((note) => (
        <li key={`${note.rule}-${note.text}`} className={styles.note}>
          <Info aria-hidden className={common.iconSmall} />
          <span>{note.text}</span>
        </li>
      ))}
    </ul>
  );
}

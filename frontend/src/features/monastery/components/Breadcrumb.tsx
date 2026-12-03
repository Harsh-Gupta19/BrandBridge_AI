import { ChevronRight } from "lucide-react";
import { Fragment } from "react";

import { mt } from "../strings";

import styles from "./Breadcrumb.module.scss";

export interface Crumb {
  label: string;
  href?: string; // the last crumb (this page) has none
}

/** Home › experiment › section: where the reader is, each level a link back. */
export function Breadcrumb({ items }: { items: Crumb[] }) {
  return (
    <nav aria-label={mt("nav.breadcrumb")} className={styles.root}>
      <ol className={styles.list}>
        {items.map((c, i) => (
          <Fragment key={`${c.label}-${i}`}>
            {i > 0 && (
              <li aria-hidden className={styles.separator}>
                <ChevronRight className={styles.separatorIcon} />
              </li>
            )}
            <li className={styles.item}>
              {c.href ? (
                <a href={c.href} className={styles.link}>
                  {c.label}
                </a>
              ) : (
                <span aria-current="page" className={styles.current}>
                  {c.label}
                </span>
              )}
            </li>
          </Fragment>
        ))}
      </ol>
    </nav>
  );
}

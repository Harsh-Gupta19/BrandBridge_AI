import { ChevronRight } from "lucide-react";
import { Link } from "react-router-dom";

import common from "@/common.module.scss";

import styles from "./Breadcrumb.module.scss";

export interface Crumb {
  label: string;
  to?: string;
}

// "Campaigns > Millet Munchies > Discover": the trail above a page title.
export function Breadcrumb({ items }: { items: Crumb[] }) {
  return (
    <nav className={styles.trail} aria-label="Breadcrumb">
      {items.map((item, i) => (
        <span key={`${item.label}-${i}`} className={styles.crumb}>
          {i > 0 ? <ChevronRight className={common.iconSmall} aria-hidden /> : null}
          {item.to ? (
            <Link to={item.to} className={styles.link}>
              {item.label}
            </Link>
          ) : (
            <span className={styles.current} aria-current="page">
              {item.label}
            </span>
          )}
        </span>
      ))}
    </nav>
  );
}

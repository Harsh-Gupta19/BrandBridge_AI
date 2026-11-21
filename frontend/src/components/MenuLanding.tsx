import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import common from "@/common.module.scss";

import styles from "./MenuLanding.module.scss";

interface MenuLandingProps {
  title: string;
  description: string;
  icon: LucideIcon;
  emptyTitle: string;
  emptyText: string;
  /** Links that take the user somewhere useful. */
  children: ReactNode;
}

// What a menu item shows when the page it normally opens does not exist yet
// (Discover with no live campaign, Knowledge with no brand to ask).
export function MenuLanding({
  title,
  description,
  icon: Icon,
  emptyTitle,
  emptyText,
  children,
}: MenuLandingProps) {
  return (
    <section className={styles.root}>
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>{title}</h1>
        <p className={common.pageDescription}>{description}</p>
      </header>
      <Empty className={styles.empty}>
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <Icon />
          </EmptyMedia>
          <EmptyTitle>{emptyTitle}</EmptyTitle>
          <EmptyDescription>{emptyText}</EmptyDescription>
        </EmptyHeader>
        <EmptyContent className={styles.actions}>{children}</EmptyContent>
      </Empty>
    </section>
  );
}

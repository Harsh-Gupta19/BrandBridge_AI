import type { ReactNode } from "react";

import { BrandLogo } from "@/components/BrandLogo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { trans } from "@/i18n";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { AuthPanel } from "./AuthPanel";

import styles from "./AuthLayout.module.scss";

interface AuthLayoutProps {
  children: ReactNode;
  className?: string;
}

// Split screen for login / register / password reset: form on the left, brand panel on the right (lg+).
export const AuthLayout = ({ children, className }: AuthLayoutProps) => {
  return (
    <div className={mergeClassProp(styles.root, className)}>
      <div className={styles.formColumn}>
        <div className={styles.topBar}>
          <BrandLogo />
          <ThemeToggle />
        </div>
        <main className={styles.main}>
          {children}
        </main>
        <footer className={common.hint}>{trans("common.footer")}</footer>
      </div>
      <AuthPanel />
    </div>
  );
};

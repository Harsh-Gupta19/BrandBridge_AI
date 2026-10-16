import { Eye, EyeOff, Lock, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { trans } from "@/i18n";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./RailCard.module.scss";

type RailCardProps = {
  icon: LucideIcon;
  title: string;
  subtitle?: string;
  children: ReactNode;
  tone?: "card" | "muted";
};

// A note in the setup rail: "What we read, exactly", "Why we ask"…
export function RailCard({ icon: Icon, title, subtitle, children, tone = "card" }: RailCardProps) {
  return (
    <Card
      size="sm"
      className={mergeClassProp(tone === "muted" && common.calloutMuted)}
    >
      <CardHeader>
        <CardTitle className={styles.title}>
          <Icon className={common.iconMuted} aria-hidden />
          {title}
        </CardTitle>
        {subtitle ? <CardDescription className={styles.subtitle}>{subtitle}</CardDescription> : null}
      </CardHeader>
      <CardContent className={styles.body}>{children}</CardContent>
    </Card>
  );
}

/** A label column and its explanation: "WE READ  Followers, views…". */
export function RailFact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={styles.fact}>
      <span className={styles.factLabel}>{label}</span>
      <span>{children}</span>
    </div>
  );
}

/** Whether brands see a field: "Minimum budget · Hidden". */
export function RailVisibility({
  title,
  hint,
  shown,
}: {
  title: string;
  hint: string;
  shown: boolean;
}) {
  const Icon = shown ? Eye : EyeOff;
  return (
    <div className={styles.visibility}>
      <Icon
        className={mergeClassProp(styles.visibilityIcon, shown && styles.visibilityIconShown)}
        aria-hidden
      />
      <span className={styles.visibilityTitle}>{title}</span>
      {shown ? (
        <Badge className={common.badgeSuccess}>
          {trans("creatorSetup.rates.rail.shown")}
        </Badge>
      ) : (
        <Badge variant="secondary">
          <Lock aria-hidden />
          {trans("creatorSetup.rates.rail.hidden")}
        </Badge>
      )}
      <span className={styles.visibilityHint}>{hint}</span>
    </div>
  );
}

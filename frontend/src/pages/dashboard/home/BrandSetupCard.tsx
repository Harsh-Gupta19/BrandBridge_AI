import { ArrowRight, Building2, Circle, CircleDashed } from "lucide-react";

import { paths } from "@/app/paths";
import { CompletenessBar } from "@/components/CompletenessBar";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card";
import { useAuthStore } from "@/features/auth/authStore";
import { PUBLISH_THRESHOLD } from "@/features/creators/setup/setupFlow";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans, type TranslationKey } from "@/i18n";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./SetupCard.module.scss";

const steps: { labelKey: TranslationKey; sectionKey: TranslationKey }[] = [
  { labelKey: "home.brand.checklist.company", sectionKey: "home.brand.sections.company" },
  { labelKey: "home.brand.checklist.products", sectionKey: "home.brand.sections.products" },
  { labelKey: "home.brand.checklist.campaign", sectionKey: "home.brand.sections.campaign" },
];

// Brand setup (D01–D02) is built after the creator flow; until then this card only routes there.
export function BrandSetupCard() {
  const setActiveRole = useAuthStore((state) => state.setActiveRole);
  const { navigateTo } = useAppNavigate();

  return (
    <Card className={styles.card}>
      <CardHeader className={styles.header}>
        <Avatar size="lg" className={mergeClassProp(styles.avatar, styles.brandAvatar)}>
          <AvatarFallback className={styles.brandAvatarFallback}>
            <Building2 className={common.iconLarge} aria-hidden />
          </AvatarFallback>
        </Avatar>
        <h2 className={styles.title}>{trans("home.brand.title")}</h2>
        <Badge variant="secondary" className={styles.statusBadge}>
          {trans("home.status.notStarted")}
        </Badge>
        <p className={styles.subline}>{trans("home.brand.subline")}</p>
      </CardHeader>

      <CardContent className={styles.body}>
        <div className={styles.progress}>
          <p className={styles.percentLine}>
            <span className={styles.percent}>0%</span>
            <span className={styles.percentHint}>
              {trans("home.percentComplete", { threshold: Math.round(PUBLISH_THRESHOLD * 100) })}
            </span>
          </p>
          <CompletenessBar
            score={0}
            threshold={PUBLISH_THRESHOLD}
            label={trans("creatorSetup.meter.title")}
          />
        </div>
        <ul className={styles.checklist} aria-label={trans("home.checklistLabel")}>
          {steps.map(({ labelKey, sectionKey }, index) => (
            <li
              key={labelKey}
              className={mergeClassProp(
                styles.step,
                index === 0 && [styles.stepNext, styles.stepNextText],
              )}
            >
              {index === 0 ? (
                <CircleDashed className={styles.nextIcon} aria-hidden />
              ) : (
                <Circle className={common.iconMuted} aria-hidden />
              )}
              <span className={styles.stepLabel}>{trans(labelKey)}</span>
              {index === 0 ? <Badge>{trans("home.next")}</Badge> : null}
              <span className={styles.stepSection}>
                {trans(sectionKey)}
              </span>
            </li>
          ))}
        </ul>
      </CardContent>

      <CardFooter className={styles.footer}>
        <Button
          size="lg"
          onClick={() => {
            setActiveRole("BRAND");
            navigateTo(paths.dashboard.brandPortal);
          }}
        >
          {trans("home.brand.start")}
          <ArrowRight data-icon="inline-end" />
        </Button>
        <span className={common.hint}>{trans("home.brand.startsWith")}</span>
      </CardFooter>
    </Card>
  );
}

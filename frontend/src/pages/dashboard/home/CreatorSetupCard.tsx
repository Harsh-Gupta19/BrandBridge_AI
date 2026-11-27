import { ArrowRight, Circle, CircleCheck, CircleDashed, Timer } from "lucide-react";
import { Link } from "react-router-dom";

import { CompletenessBar } from "@/components/CompletenessBar";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { switchActiveRole } from "@/features/auth/session";
import { formatDateTime, initials } from "@/features/creators/setup/format";
import {
  completenessScore,
  firstStepOf,
  nextOpenSection,
  isStepUnlocked,
  pathForStep,
  PUBLISH_THRESHOLD,
  resumeStep,
  SETUP_SECTIONS,
  sectionStatus,
} from "@/features/creators/setup/setupFlow";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans, type TranslationKey } from "@/i18n";
import {
  type CreatorProfile,
  CreatorProfileStatus,
  CreatorSetupSection,
  CreatorSetupStep,
  SectionStatus,
} from "@/services/Creators/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./SetupCard.module.scss";

const checklistKeys: Record<CreatorSetupSection, TranslationKey> = {
  [CreatorSetupSection.Connect]: "home.creator.checklist.connect",
  [CreatorSetupSection.Profile]: "home.creator.checklist.profile",
  [CreatorSetupSection.Rates]: "home.creator.checklist.rates",
  [CreatorSetupSection.Values]: "home.creator.checklist.values",
};

const statusIcon = {
  [SectionStatus.Done]: <CircleCheck className={common.iconSuccess} aria-hidden />,
  [SectionStatus.InProgress]: <CircleDashed className={common.iconWarning} aria-hidden />,
  [SectionStatus.NotStarted]: <Circle className={common.iconMuted} aria-hidden />,
};

type CreatorSetupCardProps = {
  profile: CreatorProfile | null;
  email: string;
};

export function CreatorSetupCard({ profile, email }: CreatorSetupCardProps) {
  const { navigateTo } = useAppNavigate();

  const status = profile?.status ?? CreatorProfileStatus.NotStarted;
  const score = completenessScore(profile);
  const threshold = profile?.completeness.publish_threshold ?? PUBLISH_THRESHOLD;
  const percent = Math.round(score * 100);
  const next = nextOpenSection(profile);
  const doneCount = SETUP_SECTIONS.filter(
    ({ section }) => sectionStatus(profile, section) === SectionStatus.Done,
  ).length;

  const target =
    status === CreatorProfileStatus.Published ? CreatorSetupStep.Review : resumeStep(profile);
  // A03: switch to the creator role first (stored on the server), then open its setup.
  const open = (step: CreatorSetupStep) => {
    void switchActiveRole("CREATOR");
    navigateTo(pathForStep(step));
  };

  const action =
    status === CreatorProfileStatus.Published
      ? trans("home.creator.review")
      : profile
        ? trans("home.creator.continue")
        : trans("home.creator.start");

  const footnote =
    status === CreatorProfileStatus.Published
      ? trans("home.creator.live")
      : !profile
        ? trans("home.creator.startsWith")
        : score >= threshold
          ? trans("home.creator.canPublish")
          : trans("home.creator.toPublish", { points: Math.round((threshold - score) * 100) });

  const badge = {
    [CreatorProfileStatus.NotStarted]: (
      <Badge variant="secondary">{trans("home.status.notStarted")}</Badge>
    ),
    [CreatorProfileStatus.Draft]: (
      <Badge className={common.badgeWarning}>{trans("home.status.inProgress")}</Badge>
    ),
    [CreatorProfileStatus.Published]: (
      <Badge className={common.badgeSuccess}>{trans("home.status.published")}</Badge>
    ),
  }[status];

  return (
    <Card className={styles.card}>
      <CardHeader className={styles.header}>
        <Avatar size="lg" className={styles.avatar}>
          {profile?.profile_image_url ? (
            <AvatarImage src={profile.profile_image_url} alt="" />
          ) : null}
          <AvatarFallback className={styles.creatorAvatar}>
            {initials(profile?.display_name || email.split("@")[0])}
          </AvatarFallback>
        </Avatar>
        <h2 className={styles.title}>
          {profile?.display_name
            ? trans("home.creator.titleNamed", { name: profile.display_name })
            : trans("home.creator.title")}
        </h2>
        <div className={styles.statusBadge}>{badge}</div>
        <p className={styles.subline}>
          {profile
            ? `${trans("home.creator.stepsDone", { done: doneCount, total: SETUP_SECTIONS.length })} · ${trans("home.creator.lastEdited", { when: formatDateTime(profile.updated_at) })}`
            : trans("home.creator.notStartedHint")}
        </p>
      </CardHeader>

      <CardContent className={styles.body}>
        <div className={styles.progress}>
          <p className={styles.percentLine}>
            <span className={styles.percent}>{percent}%</span>
            <span className={styles.percentHint}>
              {trans("home.percentComplete", { threshold: Math.round(threshold * 100) })}
            </span>
          </p>
          <CompletenessBar
            score={score}
            threshold={threshold}
            label={trans("creatorSetup.meter.title")}
          />
        </div>

        <ul className={styles.checklist} aria-label={trans("home.checklistLabel")}>
          {SETUP_SECTIONS.map(({ section, titleKey }) => {
            const sectionState = sectionStatus(profile, section);
            const isNext = section === next && status !== CreatorProfileStatus.Published;
            const reachable = isStepUnlocked(firstStepOf(section), profile);
            const row = (
              <>
                {isNext && sectionState === SectionStatus.NotStarted ? (
                  <CircleDashed className={styles.nextIcon} aria-hidden />
                ) : (
                  statusIcon[sectionState]
                )}
                <span
                  className={mergeClassProp(
                    styles.stepLabel,
                    sectionState === SectionStatus.Done && styles.stepLabelDone,
                    isNext && styles.stepNextText,
                  )}
                >
                  {trans(checklistKeys[section])}
                </span>
                {isNext ? <Badge>{trans("home.next")}</Badge> : null}
                <span className={styles.stepSection}>
                  {trans(titleKey)}
                </span>
              </>
            );
            return (
              <li key={section}>
                {reachable ? (
                  <Link
                    to={pathForStep(firstStepOf(section))}
                    onClick={() => void switchActiveRole("CREATOR")}
                    className={mergeClassProp(
                      styles.step,
                      styles.stepLink,
                      isNext && styles.stepNext,
                    )}
                  >
                    {row}
                  </Link>
                ) : (
                  <div className={mergeClassProp(styles.step, isNext && styles.stepNext)}>{row}</div>
                )}
              </li>
            );
          })}
        </ul>

        {!profile ? (
          <p className={styles.timeHint}>
            <Timer className={common.icon} aria-hidden />
            {trans("home.creator.timeHint")}
          </p>
        ) : null}
      </CardContent>

      <CardFooter className={styles.footer}>
        <Button
          size="lg"
          className={styles.continueButton}
          onClick={() => open(target)}
        >
          {action}
          <ArrowRight data-icon="inline-end" />
        </Button>
        <span className={common.hint}>{footnote}</span>
      </CardFooter>
    </Card>
  );
}

export function CreatorSetupCardSkeleton() {
  return (
    <Card className={styles.card} aria-busy>
      <CardHeader className={styles.skeletonHeader}>
        <Skeleton className={styles.skeletonAvatar} />
        <Skeleton className={styles.skeletonTitle} />
        <Skeleton className={styles.skeletonSubline} />
      </CardHeader>
      <CardContent className={styles.skeletonBody}>
        <Skeleton className={styles.skeletonPercent} />
        <Skeleton className={styles.skeletonBar} />
        {SETUP_SECTIONS.map(({ section }) => (
          <Skeleton key={section} className={styles.skeletonStep} />
        ))}
      </CardContent>
    </Card>
  );
}

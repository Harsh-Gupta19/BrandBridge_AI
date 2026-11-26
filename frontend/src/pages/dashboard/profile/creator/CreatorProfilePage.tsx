import {
  ArrowRight,
  CalendarDays,
  Circle,
  CircleCheck,
  CircleDashed,
  Eye,
  Info,
  Palette,
  Pencil,
  RefreshCw,
  UserRound,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { paths } from "@/app/paths";
import { CompletenessBar } from "@/components/CompletenessBar";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertAction, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import {
  CONTENT_FORMATS,
  TRAVEL_SCOPES,
  audienceText,
  categoryLabel,
  languageLabel,
  platformName,
} from "@/features/creators/setup/catalog";
import { formatDateTime } from "@/features/creators/setup/format";
import {
  SETUP_SECTIONS,
  completenessScore,
  discoverableSaveStep,
  firstStepOf,
  pathForStep,
  resumeStep,
  sectionStatus,
} from "@/features/creators/setup/setupFlow";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import {
  AvailabilityStatus,
  type CreatorProfile,
  CreatorProfileStatus,
  SectionStatus,
} from "@/services/Creators/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { CreatorModelSummary } from "../../creator-setup/profile/CreatorModelSummary";
import { CreatorCardPreview } from "../../creator-setup/review/CreatorCardPreview";

import styles from "./CreatorProfilePage.module.scss";

const contentAnalysisOn = () => import.meta.env.VITE_CONTENT_ANALYSIS_ENABLED === "true";

const statusIcon = {
  [SectionStatus.Done]: <CircleCheck className={common.iconSuccess} aria-hidden />,
  [SectionStatus.InProgress]: <CircleDashed className={common.iconWarning} aria-hidden />,
  [SectionStatus.NotStarted]: <Circle className={common.iconMuted} aria-hidden />,
};

// "NAME  Priya Nair": one labelled row of an overview card.
function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={styles.row}>
      <dt>{label}</dt>
      <dd>{children || <span className={common.mutedText}>{trans("myProfile.notAdded")}</span>}</dd>
    </div>
  );
}

// A card title with its "Edit" link to the setup step that owns the section.
function CardHead({ icon: Icon, title, to }: { icon: typeof Pencil; title: string; to?: string }) {
  return (
    <CardHeader className={styles.cardHead}>
      <CardTitle className={common.cardTitleWithIcon}>
        <Icon aria-hidden className={common.iconMuted} />
        <h2>{title}</h2>
      </CardTitle>
      {to && (
        <Link
          to={to}
          className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.edit)}
          aria-label={`${trans("myProfile.edit")} · ${title}`}
        >
          <Pencil aria-hidden />
          {trans("myProfile.edit")}
        </Link>
      )}
    </CardHeader>
  );
}

function Header({ profile, onSaved }: { profile: CreatorProfile; onSaved: () => void }) {
  const [previewOpen, setPreviewOpen] = useState(false);
  const published = profile.status === CreatorProfileStatus.Published;
  const saveStep = discoverableSaveStep(profile);
  const save = useApi(
    (signal, isDiscoverable: boolean) =>
      creatorService.update(signal, profile.id, {
        // A step that is already done: the save changes no setup progress (B13).
        setup_step: saveStep!,
        profile: { is_discoverable: isDiscoverable },
      }),
    { onSuccess: onSaved, onError: () => toast.error(trans("myProfile.saveFailed")) },
  );

  return (
    <header className={styles.header}>
      <div className={styles.titleBlock}>
        <div className={common.rowWrap}>
          <h1 className={common.pageTitle}>{trans("myProfile.creator.title")}</h1>
          <Badge className={published ? common.badgeSuccess : undefined} variant="secondary">
            {trans(published ? "home.status.published" : "home.status.inProgress")}
          </Badge>
        </div>
        <p className={common.mutedText}>
          {trans(published ? "myProfile.creator.visible" : "myProfile.creator.hidden", {
            date: formatDateTime(profile.updated_at),
          })}
        </p>
      </div>
      <div className={styles.headerActions}>
        {/* Shown only once the profile is published (until then nobody can find it anyway). */}
        {published && (
          <label className={styles.switchBox}>
            <Switch
              checked={profile.is_discoverable}
              disabled={!saveStep || save.isLoading}
              onCheckedChange={(checked) => void save.execute(checked)}
              aria-describedby="discoverable-hint"
            />
            <span className={styles.switchLabel}>{trans("myProfile.discoverable")}</span>
            <span id="discoverable-hint" className={styles.srOnly}>
              {trans(
                saveStep
                  ? "myProfile.creator.discoverableHint"
                  : "myProfile.creator.discoverableReadOnly",
              )}
            </span>
          </label>
        )}
        <Button type="button" variant="outline" onClick={() => setPreviewOpen(true)}>
          <Eye aria-hidden />
          {trans("myProfile.creator.preview")}
        </Button>
      </div>
      <Dialog open={previewOpen} onOpenChange={setPreviewOpen}>
        <DialogContent className={styles.previewDialog}>
          <DialogHeader>
            <DialogTitle>{trans("myProfile.creator.previewTitle")}</DialogTitle>
            <DialogDescription>{trans("myProfile.creator.previewDescription")}</DialogDescription>
          </DialogHeader>
          <CreatorCardPreview profile={profile} />
        </DialogContent>
      </Dialog>
    </header>
  );
}

// B13 · My profile (creator): the profile at a glance, with an Edit link on every card.
export function CreatorProfilePage() {
  const request = useApi((signal) => creatorService.getMine(signal), { immediate: true });
  const analysis = useApi(
    (signal, creatorId: string) => creatorService.getAnalysis(signal, creatorId),
  );
  const { navigateTo } = useAppNavigate();
  const profile = request.data ?? null;
  // The model statuses decide the "Why Preview?" card.
  const loadAnalysis = analysis.execute;
  const profileId = profile?.id;
  useEffect(() => {
    if (contentAnalysisOn() && profileId) void loadAnalysis(profileId);
  }, [profileId, loadAnalysis]);

  if (request.error) return <ErrorScreen error={request.error} onRetry={() => void request.execute()} />;
  if (!request.data && request.isLoading) return <PageLoader />;
  if (!profile) {
    // No creator profile yet: setup starts at Connect accounts.
    return (
      <div className={styles.root}>
        <Alert>
          <Info aria-hidden />
          <AlertTitle>{trans("myProfile.finishTitle")}</AlertTitle>
          <AlertAction>
            <Button size="sm" onClick={() => navigateTo(paths.dashboard.creatorSetup.accounts)}>
              {trans("myProfile.finishAction")}
            </Button>
          </AlertAction>
        </Alert>
      </div>
    );
  }

  const score = completenessScore(profile);
  const threshold = profile.completeness.publish_threshold;
  const percent = Math.round(score * 100);
  const thresholdPercent = Math.round(threshold * 100);
  const setup = paths.dashboard.creatorSetup;
  const travel = TRAVEL_SCOPES.find((entry) => entry.value === profile.travel_scope);
  const formats = [
    ...profile.content_formats.map((format) => {
      const info = CONTENT_FORMATS.find((entry) => entry.format === format);
      return info ? trans(info.labelKey) : format;
    }),
    ...profile.custom_formats,
  ];
  const blocked = profile.availability.filter((r) => r.status === AvailabilityStatus.Unavailable);
  const preview = analysis.data?.models.some((model) => model.status === "candidate") ?? false;
  const reload = () => void request.execute();

  return (
    <div className={styles.root}>
      <Header profile={profile} onSaved={reload} />

      <nav className={styles.tabs} aria-label={trans("myProfile.creator.tabsLabel")}>
        <span className={mergeClassProp(styles.tab, styles.tabCurrent)} aria-current="page">
          {trans("myProfile.creator.tabs.overview")}
        </span>
        <Link className={styles.tab} to={setup.accounts}>
          {trans("myProfile.creator.tabs.accounts")}
        </Link>
        <Link className={styles.tab} to={setup.basics}>
          {trans("myProfile.creator.tabs.profile")}
        </Link>
        {contentAnalysisOn() && (
          <Link className={styles.tab} to={paths.dashboard.profileContent}>
            {trans("myProfile.creator.tabs.insights")}
          </Link>
        )}
        <Link className={styles.tab} to={setup.ratesAvailability}>
          {trans("myProfile.creator.tabs.rates")}
        </Link>
        <Link className={styles.tab} to={setup.values}>
          {trans("myProfile.creator.tabs.values")}
        </Link>
      </nav>

      {score < threshold && (
        <Alert className={styles.finish}>
          <Info aria-hidden />
          <AlertTitle>{trans("myProfile.finishTitle")}</AlertTitle>
          <AlertDescription>
            {trans("myProfile.finishBody", { threshold: thresholdPercent, percent })}
          </AlertDescription>
          <AlertAction>
            <Button size="sm" onClick={() => navigateTo(pathForStep(resumeStep(profile)))}>
              {trans("myProfile.finishAction")}
              <ArrowRight data-icon="inline-end" />
            </Button>
          </AlertAction>
        </Alert>
      )}

      <div className={styles.columns}>
        <div className={styles.main}>
          <div className={styles.pair}>
            <Card>
              <CardHead icon={UserRound} title={trans("myProfile.creator.aboutTitle")} to={setup.basics} />
              <CardContent>
                <dl className={styles.rows}>
                  <Row label={trans("myProfile.creator.name")}>{profile.display_name}</Row>
                  <Row label={trans("myProfile.creator.headline")}>{profile.headline}</Row>
                  <Row label={trans("myProfile.creator.where")}>
                    {[profile.city, travel && trans(travel.labelKey)].filter(Boolean).join(" · ")}
                  </Row>
                  <Row label={trans("myProfile.creator.languages")}>
                    {profile.languages.map(languageLabel).join(", ")}
                  </Row>
                </dl>
              </CardContent>
            </Card>
            <Card>
              <CardHead icon={Palette} title={trans("myProfile.creator.createTitle")} to={setup.content} />
              <CardContent>
                <dl className={styles.rows}>
                  <Row label={trans("myProfile.creator.categories")}>
                    {profile.categories.map(categoryLabel).join(", ")}
                  </Row>
                  <Row label={trans("myProfile.creator.topics")}>
                    {profile.content_topics.join(" · ")}
                  </Row>
                  <Row label={trans("myProfile.creator.formats")}>{formats.join(", ")}</Row>
                </dl>
              </CardContent>
            </Card>
          </div>

          {/* Content insights: hidden with content analysis off (the card hides itself when the
              API answers "disabled"). */}
          {contentAnalysisOn() && (
            <CreatorModelSummary
              compact
              creatorId={profile.id}
              accounts={profile.social_accounts}
              footer={
                <>
                  <Link
                    to={paths.dashboard.profileContent}
                    className={buttonVariants({ variant: "outline", size: "sm" })}
                  >
                    {trans("contentInsights.openInsights")}
                    <ArrowRight data-icon="inline-end" />
                  </Link>
                  <span className={common.hint}>{trans("contentInsights.fixThere")}</span>
                </>
              }
            />
          )}

          <Card>
            <CardHead icon={RefreshCw} title={trans("myProfile.creator.accountsTitle")} />
            <CardContent>
              {profile.social_accounts.length ? (
                <ul className={styles.accounts}>
                  {profile.social_accounts.map((account) => (
                    <li key={account.id} className={styles.account}>
                      <PlatformIcon platform={account.platform} variant="tile" />
                      <div className={styles.accountText}>
                        <p className={common.rowWrap}>
                          <strong>{platformName(account.platform)}</strong>
                          {account.verified_by_oauth && (
                            <Badge className={common.badgeSuccess}>{trans("myProfile.verified")}</Badge>
                          )}
                        </p>
                        <p className={common.mutedText}>
                          {[
                            `@${account.handle}`,
                            audienceText(account.platform, account.metrics?.followers ?? null),
                            account.last_synced_at
                              ? trans("myProfile.creator.synced", {
                                  date: formatDateTime(account.last_synced_at),
                                })
                              : trans("myProfile.creator.notSynced"),
                          ].join(" · ")}
                        </p>
                      </div>
                      <Link
                        to={setup.accounts}
                        className={buttonVariants({ variant: "outline", size: "sm" })}
                      >
                        {trans("myProfile.creator.reconnect")}
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className={styles.empty}>
                  <p className={common.mutedText}>{trans("myProfile.creator.noAccounts")}</p>
                  <Link to={setup.accounts} className={buttonVariants({ size: "sm" })}>
                    {trans("myProfile.creator.connect")}
                  </Link>
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card>
            <CardHeader className={styles.cardHead}>
              <CardTitle className={common.cardTitle}>
                <h2>{trans("myProfile.completenessTitle")}</h2>
              </CardTitle>
              <span className={styles.percent}>{percent}%</span>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <CompletenessBar
                score={score}
                threshold={threshold}
                label={trans("myProfile.completenessTitle")}
              />
              <p className={common.hint}>
                {trans("myProfile.publishNeeds", { threshold: thresholdPercent })}{" "}
                {score >= threshold && trans("myProfile.canPublish")}
              </p>
              <ul className={styles.sections}>
                {SETUP_SECTIONS.map(({ section, titleKey, hintKey }) => {
                  const status = sectionStatus(profile, section);
                  return (
                    <li key={section}>
                      <Link to={pathForStep(firstStepOf(section))} className={styles.section}>
                        {statusIcon[status]}
                        <span className={styles.sectionText}>
                          <span className={styles.sectionTitle}>{trans(titleKey)}</span>
                          <span className={common.mutedText}>{trans(hintKey)}</span>
                        </span>
                        <Badge
                          variant="secondary"
                          className={
                            status === SectionStatus.Done
                              ? common.badgeSuccess
                              : status === SectionStatus.InProgress
                                ? common.badgeWarning
                                : undefined
                          }
                        >
                          {trans(
                            status === SectionStatus.Done
                              ? "myProfile.sectionDone"
                              : status === SectionStatus.InProgress
                                ? "home.status.inProgress"
                                : "home.status.notStarted",
                          )}
                        </Badge>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </CardContent>
          </Card>

          {preview && (
            <Card>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  <h2>{trans("myProfile.creator.whyPreviewTitle")}</h2>
                </CardTitle>
              </CardHeader>
              <CardContent>
                <p className={common.mutedText}>{trans("creatorModelSummary.previewBody")}</p>
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHead
              icon={CalendarDays}
              title={trans("myProfile.creator.availabilityTitle")}
              to={setup.ratesAvailability}
            />
            <CardContent className={common.rowWrap}>
              <Badge
                variant="secondary"
                className={profile.preferences.is_paused ? common.badgeWarning : common.badgeSuccess}
              >
                {trans(profile.preferences.is_paused ? "myProfile.creator.onBreak" : "myProfile.creator.openNow")}
              </Badge>
              <span className={common.mutedText}>
                {blocked.length
                  ? trans("myProfile.creator.blocked", { count: blocked.length })
                  : trans("myProfile.creator.nothingBlocked")}
              </span>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

export { CreatorProfilePage as Component };

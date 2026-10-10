import { CalendarClock, CircleCheck, History, Scale } from "lucide-react";

import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Spinner } from "@/components/ui/spinner";
import { platformInfo, platformName } from "@/features/creators/setup/catalog";
import {
  formatCompact,
  formatDateTime,
  formatNumber,
  formatPercent,
} from "@/features/creators/setup/format";
import { useCreatorSetup, useSaveStep } from "@/features/creators/setup/useCreatorSetup";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";
import {
  ContentAnalysisStatus,
  CreatorSetupStep,
  type SocialAccount,
} from "@/services/Creators/types";

import { RailCard, RailFact } from "../RailCard";
import { SetupColumns } from "../SetupColumns";
import { SetupFooter } from "../SetupFooter";
import { AccountStatusBadge } from "./PlatformAccountRow";
import { RecentPostsCard } from "./RecentPostsCard";

import styles from "./FirstSyncPage.module.scss";

function MetricTile({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <div className="grid content-start gap-1 rounded-lg border p-3">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="font-heading text-2xl font-bold">{value}</span>
      {detail ? <span className="text-xs text-muted-foreground">{detail}</span> : null}
    </div>
  );
}

function AccountNumbers({ account }: { account: SocialAccount }) {
  const metrics = account.metrics;
  const name = platformName(account.platform);
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <PlatformIcon platform={account.platform} />
        <span className="font-medium">
          {name} · @{account.handle}
        </span>
        <AccountStatusBadge account={account} />
        <span className="ml-auto text-xs text-muted-foreground">
          {trans("creatorSetup.metrics.asOf", { date: formatDateTime(metrics?.captured_at) })}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <MetricTile
          label={trans(platformInfo(account.platform).audienceKey)}
          value={formatCompact(metrics?.followers)}
          detail={formatNumber(metrics?.followers)}
        />
        <MetricTile
          label={trans("creatorSetup.metrics.medianViews")}
          value={formatCompact(metrics?.median_views)}
          detail={
            metrics?.median_views != null
              ? trans("creatorSetup.metrics.perPost", { count: metrics.sample_size ?? 30 })
              : trans("creatorSetup.metrics.notAvailable")
          }
        />
        {metrics?.engagement_rate != null ? (
          <MetricTile
            label={trans("creatorSetup.metrics.engagement")}
            value={formatPercent(metrics.engagement_rate)}
          />
        ) : (
          <div className="grid content-start gap-1 rounded-lg border border-dashed p-3 text-xs text-muted-foreground">
            <span>{trans("creatorSetup.metrics.engagement")}</span>
            <span className="text-sm text-foreground">
              {trans("creatorSetup.metrics.engagementLater")}
            </span>
            <span>{trans("creatorSetup.metrics.engagementLaterHint", { platform: name })}</span>
          </div>
        )}
        <MetricTile
          label={trans("creatorSetup.metrics.posts30")}
          value={formatNumber(metrics?.posts_last_30_days)}
          detail={
            metrics?.posts_last_30_days != null
              ? trans("creatorSetup.metrics.aboutPerWeek", {
                  count: Math.max(1, Math.round(metrics.posts_last_30_days / 4.3)),
                })
              : undefined
          }
        />
      </div>
    </div>
  );
}

// B02 · First sync. What we read from each account, with the date brands will see beside it.
export function FirstSyncPage() {
  const { profile, goToStep } = useCreatorSetup();
  const save = useSaveStep();
  if (!profile) return null;

  const accounts = profile.social_accounts;
  const totalPosts = accounts.reduce((sum, account) => sum + account.content_items_count, 0);
  const analysisRunning = profile.content_analysis.status === ContentAnalysisStatus.Running;
  const lastRead =
    accounts
      .map((account) => account.last_synced_at)
      .sort()
      .at(-1) ?? null;
  const skewed = accounts.find(
    (account) =>
      account.metrics?.average_views != null &&
      account.metrics.median_views != null &&
      account.metrics.average_views > account.metrics.median_views * 1.2,
  );

  const checklist = [
    {
      label: trans("creatorSetup.firstSync.checklist.verified"),
      detail: accounts.map((account) => `@${account.handle}`).join(" · "),
      done: true,
    },
    {
      label: trans("creatorSetup.firstSync.checklist.numbers"),
      detail: trans("creatorSetup.firstSync.checklist.numbersDetail"),
      done: true,
    },
    {
      label: trans("creatorSetup.firstSync.checklist.posts", { count: totalPosts }),
      detail: trans("creatorSetup.firstSync.checklist.postsDetail"),
      done: true,
    },
    {
      label: trans("creatorSetup.firstSync.checklist.learning"),
      detail: analysisRunning
        ? trans("creatorSetup.firstSync.checklist.learningRunning")
        : trans("creatorSetup.firstSync.checklist.learningDetail"),
      done: !analysisRunning,
    },
  ];

  return (
    <div className={cn(styles.root)}>
      <SetupColumns
        aside={
          <RailCard icon={CalendarClock} title={trans("creatorSetup.firstSync.rail.title")}>
            <RailFact label={trans("creatorSetup.firstSync.rail.savedLabel")}>
              {trans("creatorSetup.firstSync.rail.saved", { date: formatDateTime(lastRead) })}
            </RailFact>
            <RailFact label={trans("creatorSetup.firstSync.rail.brandsLabel")}>
              {trans("creatorSetup.firstSync.rail.brands")}
            </RailFact>
            <RailFact label={trans("creatorSetup.firstSync.rail.failsLabel")}>
              {trans("creatorSetup.firstSync.rail.fails")}
            </RailFact>
          </RailCard>
        }
      >
        <Card className="[--card-spacing:--spacing(6)]">
          <CardHeader>
            <CardTitle className="text-lg">
              {trans("creatorSetup.firstSync.readingTitle")}
            </CardTitle>
            <CardDescription>
              {trans("creatorSetup.firstSync.readingDescription", {
                platforms: accounts.map((account) => platformName(account.platform)).join(" · "),
              })}
            </CardDescription>
            <CardAction>
              <Badge className="bg-success/15 text-success">
                <CircleCheck aria-hidden />
                {trans("creatorSetup.firstSync.done")}
              </Badge>
            </CardAction>
          </CardHeader>
          <CardContent className="grid gap-4">
            <Progress
              value={100}
              aria-hidden
              className="h-2 *:data-[slot=progress-indicator]:bg-success"
            />
            <ul className="grid divide-y">
              {checklist.map((row) => (
                <li key={row.label} className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
                  {row.done ? (
                    <CircleCheck className="mt-0.5 size-4 text-success" aria-hidden />
                  ) : (
                    <Spinner className="mt-0.5 text-primary" />
                  )}
                  <span className="grid flex-1 gap-0.5">
                    <span className="text-sm font-medium">{row.label}</span>
                    <span className="text-xs text-muted-foreground">{row.detail}</span>
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {row.done ? formatDateTime(lastRead) : null}
                  </span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card className="[--card-spacing:--spacing(6)]">
          <CardHeader>
            <CardTitle className="text-lg">
              {trans("creatorSetup.firstSync.cameBackTitle")}
            </CardTitle>
            <CardDescription>{trans("creatorSetup.firstSync.cameBackDescription")}</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-6">
            {accounts.map((account) => (
              <AccountNumbers key={account.id} account={account} />
            ))}
          </CardContent>
        </Card>

        <RecentPostsCard creatorId={profile.id} />

        {skewed?.metrics ? (
          <Alert className="bg-muted/60">
            <Scale aria-hidden />
            <AlertTitle>{trans("creatorSetup.firstSync.medianTitle")}</AlertTitle>
            <AlertDescription>
              {trans("creatorSetup.firstSync.medianBody", {
                platform: platformName(skewed.platform),
                average: formatNumber(skewed.metrics.average_views),
                median: formatNumber(skewed.metrics.median_views),
              })}
            </AlertDescription>
          </Alert>
        ) : null}
        <Alert className="bg-muted/60">
          <History aria-hidden />
          <AlertTitle>{trans("creatorSetup.firstSync.keptTitle")}</AlertTitle>
          <AlertDescription>
            {trans("creatorSetup.firstSync.keptBody", { date: formatDateTime(lastRead) })}
          </AlertDescription>
        </Alert>

        <SetupFooter
          onBack={() => goToStep(CreatorSetupStep.ConnectAccounts)}
          backLabel={trans("creatorSetup.firstSync.backToAccounts")}
          onContinue={() => void save.execute({ setup_step: CreatorSetupStep.FirstSync })}
          saving={save.isLoading}
          error={save.error}
        />
      </SetupColumns>
    </div>
  );
}

export { FirstSyncPage as Component };

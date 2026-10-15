import {
  ArrowRight,
  BarChart3,
  CircleCheck,
  Handshake,
  IndianRupee,
  Inbox,
  Megaphone,
  Plus,
  TriangleAlert,
  UserPlus,
} from "lucide-react";
import { Link, Navigate } from "react-router-dom";
import { toast } from "sonner";

import { paths } from "@/app/paths";
import { CompletenessBar } from "@/components/CompletenessBar";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Progress } from "@/components/ui/progress";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  BRAND_PUBLISH_THRESHOLD,
  brandCompletenessScore,
  canPublishBrand,
  pathForBrandStep,
  resumeBrandStep,
} from "@/features/brands/setup/brandSetupFlow";
import {
  campaignAction,
  campaignWindow,
  DRAFT_STATUSES,
  statusClass,
  statusLabel,
} from "@/features/campaigns/campaignDisplay";
import { pathForCampaignStep } from "@/features/campaigns/campaignFlow";
import { formatNumber, initials } from "@/features/creators/setup/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import { BrandProfileStatus, type PendingDecision } from "@/services/Brands/types";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus, CampaignStep } from "@/services/Campaigns/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./BrandPortalPage.module.scss";

const DAY = 24 * 60 * 60 * 1000;

/** ₹2,49,000 → "₹2.49L"; under a lakh, the full amount. */
function shortRupees(amount: number) {
  if (amount < 100_000) return formatCurrency(amount);
  return `₹${(amount / 100_000).toFixed(2).replace(/\.?0+$/, "")}L`;
}

const percent = (share: number) => `${Math.round(share * 100)}%`;

/** Where a waiting decision opens, and what its button says. */
function decisionAction(decision: PendingDecision) {
  if (decision.kind === "BRIEF") {
    return {
      to: pathForCampaignStep(CampaignStep.CheckBrief, decision.campaign_id),
      label: trans("brandSetup.home.checkConfirm"),
    };
  }
  return {
    to: paths.dashboard.proposals,
    label: decision.kind === "DRAFT" ? trans("brandSetup.home.reviewDraft") : trans("brandSetup.home.review"),
  };
}

// D05 · Brand home: what needs a decision, what is running, and whether anything is stuck.
export function BrandPortalPage() {
  const brand = useApi(brandService.getMine, { immediate: true });
  const dashboard = useApi(brandService.getDashboard, { immediate: true });
  const campaigns = useApi((signal) => campaignService.listMine(signal), { immediate: true });

  const error = brand.error ?? campaigns.error;
  if (error) {
    return (
      <ErrorScreen
        error={error}
        onRetry={() => {
          void brand.execute();
          void campaigns.execute();
        }}
      />
    );
  }
  if (brand.response === undefined || !campaigns.data) return <PageLoader />;
  // No brand yet: start setup.
  if (!brand.data) return <Navigate to={paths.dashboard.brandSetup.accounts} replace />;

  const profile = brand.data;
  const list = campaigns.data;
  const stats = dashboard.data;
  const score = brandCompletenessScore(profile);
  const live = list.filter((campaign) => campaign.status === CampaignStatus.Published);
  const unconfirmed = list.filter((campaign) => campaign.status === CampaignStatus.Parsed);
  // The oldest brief that was read but never confirmed is the thing most likely to be stuck.
  const stuck = [...unconfirmed].sort((a, b) => a.updated_at.localeCompare(b.updated_at))[0];
  const stuckDays = stuck ? Math.max(1, Math.round((Date.now() - Date.parse(stuck.updated_at)) / DAY)) : 0;
  const pending = stats?.pending ?? [];
  const people = pending.filter((decision) => decision.creator_name);
  const budgetLeft = (stats?.budget_inr ?? 0) - (stats?.committed_spend_inr ?? 0);
  const biggest = [...live].sort((a, b) => (b.budget_max ?? 0) - (a.budget_max ?? 0))[0];
  const quarter = stats?.quarter;
  const today = new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });

  const statCards = [
    {
      icon: Inbox,
      label: trans("brandSetup.home.stats.decisions"),
      value: String(pending.length),
      hint: trans("brandSetup.home.stats.decisionsHint"),
    },
    {
      icon: Megaphone,
      label: trans("brandSetup.home.stats.live"),
      value: String(live.length),
      hint: unconfirmed.length
        ? trans("brandSetup.home.stats.unconfirmed", { count: unconfirmed.length })
        : trans("brandSetup.home.stats.noneWaiting"),
    },
    {
      icon: Handshake,
      label: trans("brandSetup.home.stats.collaborations"),
      value: String(stats?.active_collaborations ?? 0),
      hint: stats?.active_collaborations_detail ?? trans("brandSetup.home.stats.noCollaborations"),
    },
    {
      icon: IndianRupee,
      label: trans("brandSetup.home.stats.budgetLeft"),
      value: shortRupees(Math.max(0, budgetLeft)),
      hint: biggest?.budget_max
        ? trans("brandSetup.home.stats.committed", {
            title: biggest.title,
            used: formatCurrency(biggest.committed_spend_inr),
            total: formatCurrency(biggest.budget_max),
          })
        : trans("brandSetup.home.stats.noBudget"),
    },
  ];

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <p className={mergeClassProp(common.pageEyebrow, styles.eyebrow)}>{today}</p>
          <h1 className={common.pageTitle}>{profile.brand_name || trans("brandSetup.home.titleUnnamed")}</h1>
        </div>
        <div className={common.rowWrap}>
          <Button
            type="button"
            variant="outline"
            size="lg"
            onClick={() => toast.info(trans("campaign.list.notYet"))}
          >
            <UserPlus data-icon="inline-start" />
            {trans("brandSetup.home.invite")}
          </Button>
          <Link to={paths.dashboard.newCampaign.root} className={buttonVariants({ size: "lg" })}>
            <Plus data-icon="inline-start" />
            {trans("brandSetup.home.newCampaign")}
          </Link>
        </div>
      </header>

      {profile.status !== BrandProfileStatus.Published ? (
        <Card size="sm" className={styles.setup}>
          <CardHeader className={styles.setupHeader}>
            <div className={common.stackTight}>
              <CardTitle className={common.cardTitle}>
                {canPublishBrand(profile) ? trans("brandSetup.home.readyTitle") : trans("brandSetup.home.setupTitle")}
              </CardTitle>
              <CardDescription>
                {canPublishBrand(profile)
                  ? trans("brandSetup.home.readyBody", { percent: Math.round(score * 100) })
                  : trans("brandSetup.home.setupBody", {
                      percent: Math.round(score * 100),
                      threshold: Math.round(BRAND_PUBLISH_THRESHOLD * 100),
                    })}
              </CardDescription>
            </div>
            <Link
              to={canPublishBrand(profile) ? paths.dashboard.brandSetup.complete : pathForBrandStep(resumeBrandStep(profile))}
              className={buttonVariants({ variant: canPublishBrand(profile) ? "default" : "outline" })}
            >
              {canPublishBrand(profile) ? trans("brandSetup.home.publishNow") : trans("brandSetup.home.continueSetup")}
              <ArrowRight data-icon="inline-end" />
            </Link>
          </CardHeader>
          <CardContent>
            <CompletenessBar score={score} threshold={BRAND_PUBLISH_THRESHOLD} label={trans("brandSetup.meter.title")} />
          </CardContent>
        </Card>
      ) : null}

      <div className={styles.stats}>
        {statCards.map(({ icon: Icon, label, value, hint }) => (
          <Card key={label} size="sm">
            <CardContent className={styles.stat}>
              <span className={styles.statLabel}>
                <Icon className={common.iconMuted} aria-hidden />
                {label}
              </span>
              <span className={styles.statValue}>{value}</span>
              <span className={common.hint}>{hint}</span>
            </CardContent>
          </Card>
        ))}
      </div>

      {stuck ? (
        <Alert className={styles.attention}>
          <TriangleAlert aria-hidden />
          <AlertTitle>{trans("brandSetup.home.attentionTitle")}</AlertTitle>
          <AlertDescription className={styles.attentionBody}>
            <span>{trans("brandSetup.home.attentionBody", { title: stuck.title, days: stuckDays })}</span>
            <Link
              to={pathForCampaignStep(CampaignStep.CheckBrief, stuck.id)}
              className={buttonVariants({ variant: "outline" })}
            >
              {trans("brandSetup.home.checkConfirm")}
            </Link>
          </AlertDescription>
        </Alert>
      ) : null}

      <div className={styles.columns}>
        <div className={styles.main}>
          <Card>
            <CardHeader className={styles.cardHeader}>
              <CardTitle className={common.cardTitle}>{trans("brandSetup.home.campaignsTitle")}</CardTitle>
              {list.length ? (
                <Link to={paths.dashboard.campaigns} className={buttonVariants({ variant: "ghost", size: "sm" })}>
                  {trans("brandSetup.home.viewAll")}
                  <ArrowRight data-icon="inline-end" />
                </Link>
              ) : null}
            </CardHeader>
            <CardContent>
              {list.length ? (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{trans("campaign.list.columns.campaign")}</TableHead>
                      <TableHead>{trans("campaign.list.columns.state")}</TableHead>
                      <TableHead className={styles.number}>{trans("campaign.list.columns.matched")}</TableHead>
                      <TableHead className={styles.number}>{trans("campaign.list.columns.invited")}</TableHead>
                      <TableHead className={styles.number}>{trans("campaign.list.columns.signed")}</TableHead>
                      <TableHead>{trans("campaign.list.columns.window")}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {list.slice(0, 4).map((campaign) => {
                      const drafted = DRAFT_STATUSES.includes(campaign.status);
                      return (
                        <TableRow key={campaign.id}>
                          <TableCell>
                            <span className={common.textColumn}>
                              <Link to={campaignAction(campaign).path} className={styles.itemTitle}>
                                {campaign.title || "—"}
                              </Link>
                              {campaign.product_name ? <span className={common.hint}>{campaign.product_name}</span> : null}
                            </span>
                          </TableCell>
                          <TableCell>
                            <Badge
                              variant={statusClass(campaign.status) ? "default" : "secondary"}
                              className={statusClass(campaign.status)}
                            >
                              {statusLabel(campaign.status)}
                            </Badge>
                          </TableCell>
                          <TableCell className={mergeClassProp(styles.number, common.numeric)}>
                            {drafted ? "—" : campaign.matched}
                          </TableCell>
                          <TableCell className={mergeClassProp(styles.number, common.numeric)}>
                            {drafted ? "—" : campaign.invited}
                          </TableCell>
                          <TableCell className={mergeClassProp(styles.number, common.numeric)}>
                            {drafted ? "—" : campaign.signed}
                          </TableCell>
                          <TableCell className={styles.nowrap}>{campaignWindow(campaign)}</TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              ) : (
                <Empty className={styles.empty}>
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <Megaphone />
                    </EmptyMedia>
                    <EmptyTitle>{trans("brandSetup.home.noCampaignsTitle")}</EmptyTitle>
                    <EmptyDescription>{trans("brandSetup.home.noCampaignsBody")}</EmptyDescription>
                  </EmptyHeader>
                  <EmptyContent>
                    <Link to={paths.dashboard.newCampaign.root} className={buttonVariants()}>
                      <Plus data-icon="inline-start" />
                      {trans("brandSetup.home.newCampaign")}
                    </Link>
                  </EmptyContent>
                </Empty>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className={styles.cardHeader}>
              <div className={common.stackTight}>
                <CardTitle className={common.cardTitle}>{trans("brandSetup.home.waitingTitle")}</CardTitle>
                <CardDescription>{trans("brandSetup.home.waitingBody")}</CardDescription>
              </div>
              {people.length ? (
                <Link to={paths.dashboard.proposals} className={buttonVariants({ variant: "ghost", size: "sm" })}>
                  {trans("brandSetup.home.allInProposals", { count: people.length })}
                  <ArrowRight data-icon="inline-end" />
                </Link>
              ) : null}
            </CardHeader>
            <CardContent>
              {pending.length ? (
                <ul className={styles.list}>
                  {pending.map((decision) => {
                    const action = decisionAction(decision);
                    return (
                      <li key={decision.id} className={styles.item}>
                        <Avatar>
                          <AvatarFallback className={styles.avatar}>
                            {decision.creator_name ? initials(decision.creator_name) : <Megaphone aria-hidden />}
                          </AvatarFallback>
                        </Avatar>
                        <span className={mergeClassProp(common.textColumn, common.grow)}>
                          <span className={styles.itemTitle}>
                            {decision.kind === "BRIEF"
                              ? trans("brandSetup.home.briefWaiting", { title: decision.title })
                              : decision.title}
                          </span>
                          <span className={common.hint}>
                            {decision.kind === "BRIEF" ? trans("brandSetup.home.briefWaitingHint") : decision.detail}
                          </span>
                        </span>
                        {decision.match != null ? (
                          <span className={styles.match}>
                            <span className={styles.matchValue}>{percent(decision.match)}</span>
                            <span className={common.hint}>{trans("brandSetup.home.match")}</span>
                          </span>
                        ) : null}
                        <Link to={action.to} className={buttonVariants({ variant: "outline", size: "sm" })}>
                          {action.label}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className={mergeClassProp(common.mutedText, common.row)}>
                  <CircleCheck className={common.iconSuccess} aria-hidden />
                  {trans("brandSetup.home.caughtUp")}
                </p>
              )}
            </CardContent>
          </Card>
        </div>

        <Card className={styles.quarter}>
          <CardHeader>
            <CardTitle className={common.cardTitleWithIcon}>
              <BarChart3 className={common.iconMuted} aria-hidden />
              {trans("brandSetup.home.quarterTitle")}
            </CardTitle>
          </CardHeader>
          <CardContent className={styles.quarterBody}>
            <div className={styles.quarterRow}>
              <p className={styles.spentLine}>
                <span className={common.mutedText}>
                  {quarter?.spent_campaign
                    ? trans("brandSetup.home.spentOf", { title: quarter.spent_campaign })
                    : trans("brandSetup.home.spentNone")}
                </span>
                <span className={styles.spentValue}>
                  {quarter?.spent_share != null ? percent(quarter.spent_share) : "—"}
                </span>
              </p>
              <Progress
                value={(quarter?.spent_share ?? 0) * 100}
                className={styles.spentBar}
                aria-label={trans("brandSetup.home.spentNone")}
              />
            </div>
            <div className={styles.quarterRow}>
              <span className={styles.quarterValue}>
                {quarter?.median_cpm_inr != null ? formatCurrency(quarter.median_cpm_inr) : "—"}
              </span>
              <span className={common.hint}>
                {quarter?.median_cpm_inr != null
                  ? trans("brandSetup.home.cpm", { count: quarter.completed_collaborations })
                  : trans("brandSetup.home.cpmEmpty")}
              </span>
            </div>
            <div className={styles.quarterRow}>
              <span className={styles.quarterValue}>
                {quarter?.invitations_accepted != null ? percent(quarter.invitations_accepted) : "—"}
              </span>
              <span className={common.hint}>{trans("brandSetup.home.accepted")}</span>
            </div>
            <div className={styles.quarterRow}>
              <span className={styles.quarterValue}>
                {quarter?.best_views != null ? formatNumber(quarter.best_views) : "—"}
              </span>
              <span className={common.hint}>
                {quarter?.best_views_label ?? trans("brandSetup.home.bestEmpty")}
              </span>
            </div>
          </CardContent>
        </Card>
      </div>
    </section>
  );
}

export { BrandPortalPage as Component };

import { ArrowRight, BarChart3, CircleCheck, Handshake, IndianRupee, Inbox, Megaphone, Plus, TriangleAlert, UserPlus } from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import {
  campaignAction,
  campaignWindow,
  CLOSED_STATUSES,
  DRAFT_STATUSES,
  LIVE_STATUSES,
  statusClass,
  statusLabel,
} from "@/features/campaigns/campaignDisplay";
import { useApi } from "@/hooks/useApi";
import { trans, type TranslationKey } from "@/i18n";
import type { BrandProfile } from "@/services/Brands/types";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus, type CampaignSummary } from "@/services/Campaigns/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./BrandDashboard.module.scss";

/** A draft untouched this many days is called out under "Needs attention". */
const STUCK_AFTER_DAYS = 2;
const DAY_MS = 24 * 60 * 60 * 1000;

const ATTENTION_TEXT: Partial<Record<CampaignStatus, TranslationKey>> = {
  [CampaignStatus.Draft]: "matching.brandHome.attentionDraft",
  [CampaignStatus.Parsed]: "matching.brandHome.attentionParsed",
  [CampaignStatus.Ready]: "matching.brandHome.attentionReady",
};

const daysSince = (iso: string) => Math.floor((Date.now() - new Date(iso).getTime()) / DAY_MS);

/** D05 Brand home (v9), shown once the brand profile is at least 60 % complete. Everything comes
 * from the brand's campaign list; proposals and collaborations arrive in a later release. */
export function BrandDashboard({ profile }: { profile: BrandProfile }) {
  const list = useApi((signal) => campaignService.listMine(signal), { immediate: true });

  if (list.error) return <ErrorScreen error={list.error} onRetry={() => void list.execute()} />;

  const all = list.data ?? [];
  const loading = !list.data;
  const live = all.filter((campaign) => LIVE_STATUSES.includes(campaign.status));
  const drafts = all.filter((campaign) => DRAFT_STATUSES.includes(campaign.status));
  const shown = all.filter((campaign) => !CLOSED_STATUSES.includes(campaign.status)).slice(0, 5);

  const budgeted = live.filter((campaign) => campaign.budget_max != null);
  const budgetTotal = budgeted.reduce((sum, campaign) => sum + (campaign.budget_max ?? 0), 0);
  const budgetUsed = budgeted.reduce((sum, campaign) => sum + campaign.committed_spend_inr, 0);
  const signed = live.reduce((sum, campaign) => sum + campaign.signed, 0);
  const invited = all.reduce((sum, campaign) => sum + campaign.invited, 0);
  const signedAll = all.reduce((sum, campaign) => sum + campaign.signed, 0);
  // "Spent of <campaign> budget": the live campaign with the largest budget.
  const biggest = [...budgeted].sort((a, b) => (b.budget_max ?? 0) - (a.budget_max ?? 0))[0];
  const spent = biggest?.budget_max ? Math.round((biggest.committed_spend_inr / biggest.budget_max) * 100) : null;

  // The draft that has waited longest, if it has waited long enough.
  const stuck = [...drafts]
    .sort((a, b) => a.updated_at.localeCompare(b.updated_at))
    .find((campaign) => daysSince(campaign.updated_at) >= STUCK_AFTER_DAYS);
  const unconfirmed = drafts.filter((campaign) => campaign.status !== CampaignStatus.Ready).length;

  return (
    <div className={styles.root}>
      <header className={styles.header}>
        <div className={common.stackTight}>
          <p className={common.pageEyebrow}>
            {new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })}
          </p>
          <h1 className={common.pageTitle}>{profile.brand_name}</h1>
        </div>
        <div className={common.rowWrap}>
          <Button type="button" variant="outline" disabled title={trans("matching.brandHome.inviteLater")}>
            <UserPlus data-icon="inline-start" />
            {trans("matching.brandHome.inviteTeammates")}
          </Button>
          <Link to={paths.dashboard.newCampaign.root} className={buttonVariants()}>
            <Plus data-icon="inline-start" />
            {trans("matching.brandHome.newCampaign")}
          </Link>
        </div>
      </header>

      <div className={styles.stats}>
        <Stat
          icon={Inbox}
          label={trans("matching.brandHome.needsDecision")}
          value={loading ? "–" : String(drafts.length)}
          hint={trans("matching.brandHome.needsDecisionHint")}
        />
        <Stat
          icon={Megaphone}
          label={trans("matching.brandHome.live")}
          value={loading ? "–" : String(live.length)}
          hint={
            unconfirmed
              ? trans("matching.brandHome.liveHint", { count: unconfirmed })
              : trans("matching.brandHome.liveHintNone")
          }
        />
        <Stat
          icon={Handshake}
          label={trans("matching.brandHome.active")}
          value={loading ? "–" : String(signed)}
          hint={trans("matching.brandHome.activeHint")}
        />
        <Stat
          icon={IndianRupee}
          label={trans("matching.brandHome.budgetLeft")}
          value={budgeted.length ? formatCurrency(budgetTotal - budgetUsed) : "–"}
          hint={
            budgeted.length
              ? trans("matching.brandHome.budgetLeftHint", {
                  used: formatCurrency(budgetUsed),
                  total: formatCurrency(budgetTotal),
                })
              : trans("matching.brandHome.budgetNone")
          }
        />
      </div>

      {stuck ? (
        <Alert className={styles.attention}>
          <TriangleAlert aria-hidden />
          <AlertTitle>{trans("matching.brandHome.attentionTitle")}</AlertTitle>
          <AlertDescription className={styles.attentionBody}>
            <span>
              {trans(ATTENTION_TEXT[stuck.status] ?? "matching.brandHome.attentionDraft", {
                title: stuck.title || "—",
                days: daysSince(stuck.updated_at),
              })}
            </span>
            <Link
              to={campaignAction(stuck).path}
              className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.attentionAction)}
            >
              {trans(
                stuck.status === CampaignStatus.Parsed
                  ? "matching.brandHome.checkConfirm"
                  : "matching.brandHome.continue",
              )}
            </Link>
          </AlertDescription>
        </Alert>
      ) : null}

      <div className={styles.layout}>
        <div className={styles.main}>
          <Card>
            <CardHeader className={styles.cardHead}>
              <CardTitle>{trans("matching.brandHome.campaignsTitle")}</CardTitle>
              <Link to={paths.dashboard.campaigns} className={styles.headLink}>
                {trans("matching.brandHome.viewAll")}
                <ArrowRight aria-hidden className={common.iconSmall} />
              </Link>
            </CardHeader>
            <CardContent className={styles.tableWrap}>
              {loading ? (
                <Skeleton className={styles.skeleton} />
              ) : shown.length === 0 ? (
                <Empty>
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <Megaphone />
                    </EmptyMedia>
                    <EmptyTitle>{trans("matching.brandHome.emptyTitle")}</EmptyTitle>
                    <EmptyDescription>{trans("matching.brandHome.emptyBody")}</EmptyDescription>
                  </EmptyHeader>
                  <EmptyContent>
                    <Link to={paths.dashboard.newCampaign.root} className={buttonVariants()}>
                      <Plus data-icon="inline-start" />
                      {trans("matching.brandHome.newCampaign")}
                    </Link>
                  </EmptyContent>
                </Empty>
              ) : (
                <CampaignTable rows={shown} />
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className={styles.cardHead}>
              <div>
                <CardTitle>{trans("matching.brandHome.waitingTitle")}</CardTitle>
                <CardDescription>{trans("matching.brandHome.waitingHint")}</CardDescription>
              </div>
              <Link to={paths.dashboard.proposals} className={styles.headLink}>
                {trans("matching.brandHome.allProposals")}
                <ArrowRight aria-hidden className={common.iconSmall} />
              </Link>
            </CardHeader>
            <CardContent>
              <p className={styles.empty}>
                <CircleCheck aria-hidden className={common.iconSmall} />
                {trans("matching.brandHome.caughtUp")}
              </p>
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <BarChart3 aria-hidden className={common.iconMuted} />
                {trans("matching.brandHome.quarterTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={styles.quarter}>
              <div className={styles.quarterRow}>
                {biggest && spent != null ? (
                  <>
                    <p className={styles.spentLine}>
                      <span>{trans("matching.brandHome.spentOf", { title: biggest.title })}</span>
                      <span className={common.numeric}>{spent}%</span>
                    </p>
                    <Progress value={Math.min(100, spent)} aria-label={trans("matching.brandHome.spentOf", { title: biggest.title })} />
                  </>
                ) : (
                  <p className={common.hint}>{trans("matching.brandHome.spentNone")}</p>
                )}
              </div>
              <QuarterFact value="–" text={trans("matching.brandHome.cpm")} />
              <QuarterFact
                value={invited ? `${Math.round((signedAll / invited) * 100)}%` : "–"}
                text={trans(invited ? "matching.brandHome.accepted" : "matching.brandHome.acceptedNone")}
              />
              <QuarterFact value="–" text={trans("matching.brandHome.bestViews")} />
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

/** Campaigns with their funnel counts; a draft shows dashes. */
function CampaignTable({ rows }: { rows: CampaignSummary[] }) {
  return (
    <table className={styles.table}>
      <thead>
        <tr>
          <th>{trans("matching.brandHome.colCampaign")}</th>
          <th>{trans("matching.brandHome.colState")}</th>
          <th className={styles.number}>{trans("matching.brandHome.colMatched")}</th>
          <th className={styles.number}>{trans("matching.brandHome.colInvited")}</th>
          <th className={styles.number}>{trans("matching.brandHome.colSigned")}</th>
          <th>{trans("matching.brandHome.colWindow")}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((campaign) => {
          const drafted = DRAFT_STATUSES.includes(campaign.status);
          return (
            <tr key={campaign.id}>
              <td>
                <Link to={campaignAction(campaign).path} className={styles.campaign}>
                  {campaign.title || "—"}
                </Link>
                {campaign.product_name ? <span className={common.hint}>{campaign.product_name}</span> : null}
              </td>
              <td>
                <Badge
                  variant={statusClass(campaign.status) ? "default" : "secondary"}
                  className={statusClass(campaign.status)}
                >
                  {statusLabel(campaign.status)}
                </Badge>
              </td>
              <td className={styles.number}>{drafted ? "—" : campaign.matched}</td>
              <td className={styles.number}>{drafted ? "—" : campaign.invited}</td>
              <td className={styles.number}>{drafted ? "—" : campaign.signed}</td>
              <td className={styles.nowrap}>{campaignWindow(campaign)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Stat({ icon: Icon, label, value, hint }: { icon: typeof Inbox; label: string; value: string; hint: string }) {
  return (
    <Card>
      <CardContent className={styles.stat}>
        <p className={styles.statLabel}>
          <Icon aria-hidden className={common.iconSmall} />
          {label}
        </p>
        <p className={styles.statValue}>{value}</p>
        <p className={common.hint}>{hint}</p>
      </CardContent>
    </Card>
  );
}

function QuarterFact({ value, text }: { value: string; text: string }) {
  return (
    <div className={styles.quarterRow}>
      <p className={styles.quarterValue}>{value}</p>
      <p className={common.hint}>{text}</p>
    </div>
  );
}

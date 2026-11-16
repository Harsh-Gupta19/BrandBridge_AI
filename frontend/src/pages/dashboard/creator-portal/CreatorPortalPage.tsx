import {
  Activity,
  ArrowRight,
  CalendarDays,
  CheckCircle2,
  Circle,
  Handshake,
  Inbox,
  Sparkles,
  TriangleAlert,
  Wallet,
} from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { bundleTotal } from "@/features/creators/cardTotal";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import {
  AvailabilityStatus,
  CreatorProfileStatus,
  Platform,
  SocialAccountStatus,
  type CreatorProfile,
} from "@/services/Creators/types";
import { proposalService } from "@/services/Proposals/proposalService";
import type { CollaborationSummary, ProposalSummary } from "@/services/Proposals/types";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { initials, percent } from "../campaigns/discovery/format";
import { proposalState, stateBadgeClass } from "../proposals/proposalState";
import styles from "./CreatorPortalPage.module.scss";

const STRONG = 0.7;
const ACTIVE = new Set(["ACTIVE", "IN_PRODUCTION", "IN_REVIEW"]);

function greeting(now: Date) {
  const h = now.getHours();
  return h < 12 ? "morning" : h < 17 ? "afternoon" : "evening";
}

function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

function sameMonth(iso: string | null, now: Date) {
  if (!iso) return false;
  const d = new Date(iso);
  return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth();
}

// B10 · Creator home: what needs a reply today, what is in progress, the best matches right now
// and whether the profile is healthy.
export function CreatorPortalPage() {
  const profile = useApi(creatorService.getMine, { immediate: true });
  const feed = useApi((signal) => recommendationService.opportunities(signal, 5), {
    immediate: true,
  });
  const proposals = useApi((signal) => proposalService.list(signal, "all"), { immediate: true });
  const board = useApi((signal) => proposalService.board(signal), { immediate: true });

  if (profile.error)
    return <ErrorScreen error={profile.error} onRetry={() => void profile.execute()} />;
  if (profile.isLoading && profile.response === undefined) return <PageLoader />;
  const p = profile.data;
  const now = new Date();

  if (!p || p.status !== CreatorProfileStatus.Published)
    return (
      <section className={styles.root}>
        <header className={common.pageHeader}>
          <span className={common.pageEyebrow}>
            {now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}
          </span>
          <h1 className={common.pageTitle}>
            {p
              ? trans("creatorHome.title", { name: p.display_name })
              : trans("creatorHome.titleNew")}
          </h1>
        </header>
        <Card className={common.cardRoomy}>
          <CardContent className={styles.unpublished}>
            <p className={common.mutedText}>{trans("creatorHome.unpublished")}</p>
            <Progress value={Math.round((p?.completeness.score ?? 0) * 100)} />
            <Link to={paths.dashboard.creatorSetup.root} className={buttonVariants()}>
              {trans("creatorHome.continueSetup")}
            </Link>
          </CardContent>
        </Card>
      </section>
    );

  const mine = (proposals.data?.items ?? []).filter((x) => x.my_side === "CREATOR");
  const waiting = mine
    .filter((x) => x.waiting_on === "ME")
    .sort((a, b) => Date.parse(a.updated_at ?? "") - Date.parse(b.updated_at ?? ""));
  const invitations = waiting.filter(
    (x) => x.status === "SUBMITTED" || x.status === "REVIEWING",
  ).length;
  const collabs = Object.values(board.data?.columns ?? {})
    .flat()
    .filter((c) => c.my_side === "CREATOR");
  const active = collabs.filter((c) => ACTIVE.has(c.status));
  const booked = collabs
    .filter((c) => c.status !== "CANCELLED" && sameMonth(c.created_at, now))
    .reduce((sum, c) => sum + (c.agreed_amount ?? 0), 0);
  const items = feed.data?.items ?? [];
  const strong = items.filter((i) => (i.scores.reciprocal ?? 0) >= STRONG).length;
  const slots = p.preferences.max_campaigns_month;
  const invitedCampaigns = new Set(waiting.map((x) => x.campaign.id));

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <span className={common.pageEyebrow}>
            {now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}
          </span>
          <h1 className={common.pageTitle}>
            {trans(`creatorHome.greeting.${greeting(now)}`, { name: p.display_name })}
          </h1>
          <p className={common.pageDescription}>
            {[
              waiting.length
                ? trans("creatorHome.summary.waiting", { n: waiting.length })
                : trans("creatorHome.summary.caughtUp"),
              trans(
                p.completeness.score >= 0.9
                  ? "creatorHome.summary.healthy"
                  : "creatorHome.summary.improve",
              ),
              strong ? trans("creatorHome.summary.matches", { n: strong }) : null,
            ]
              .filter(Boolean)
              .join(" ")}
          </p>
        </div>
        <Link to={paths.dashboard.opportunities} className={buttonVariants()}>
          <Sparkles data-icon="inline-start" />
          {trans("creatorHome.browse")}
        </Link>
      </header>

      <div className={styles.stats}>
        <Stat
          icon={<Inbox className={common.iconMuted} aria-hidden />}
          label={trans("creatorHome.stats.reply")}
          value={String(waiting.length)}
          note={trans("creatorHome.stats.replyNote", {
            invitations,
            counters: waiting.length - invitations,
          })}
        />
        <Stat
          icon={<Handshake className={common.iconMuted} aria-hidden />}
          label={trans("creatorHome.stats.active")}
          value={String(active.length)}
          note={
            active[0]
              ? `${active[0].brand.name} · ${active[0].campaign.title}`
              : trans("creatorHome.stats.noneActive")
          }
        />
        <Stat
          icon={<Sparkles className={common.iconMuted} aria-hidden />}
          label={trans("creatorHome.stats.matches")}
          value={String(items.length)}
          note={trans("creatorHome.stats.matchesNote", { n: strong })}
        />
        <Stat
          icon={<Wallet className={common.iconMuted} aria-hidden />}
          label={trans("creatorHome.stats.booked")}
          value={formatCurrency(booked)}
          note={
            slots
              ? trans("creatorHome.stats.slots", { used: active.length, total: slots })
              : trans("creatorHome.stats.noSlots")
          }
        />
      </div>

      <div className={styles.columns}>
        <div className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader className={styles.cardHeadRow}>
              <div className={common.stackSmall}>
                <CardTitle className={common.cardTitle}>
                  {trans("creatorHome.waitingTitle")}
                </CardTitle>
                <CardDescription>{trans("creatorHome.waitingBody")}</CardDescription>
              </div>
              <Link
                to={paths.dashboard.proposals}
                className={buttonVariants({ variant: "ghost", size: "sm" })}
              >
                {trans("creatorHome.allProposals")}
                <ArrowRight data-icon="inline-end" />
              </Link>
            </CardHeader>
            <CardContent className={styles.list}>
              {waiting.length ? (
                waiting.slice(0, 4).map((x) => <WaitingRow key={x.id} p={x} />)
              ) : (
                <p className={common.hint}>{trans("creatorHome.caughtUp")}</p>
              )}
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader className={styles.cardHeadRow}>
              <div className={common.stackSmall}>
                <CardTitle className={common.cardTitle}>{trans("creatorHome.feedTitle")}</CardTitle>
                <CardDescription>{trans("creatorHome.feedBody")}</CardDescription>
              </div>
              <Link
                to={paths.dashboard.opportunities}
                className={buttonVariants({ variant: "ghost", size: "sm" })}
              >
                {trans("creatorHome.openFeed")}
                <ArrowRight data-icon="inline-end" />
              </Link>
            </CardHeader>
            <CardContent>
              {items.length ? (
                <div className={styles.table} role="table">
                  <div className={mergeClassProp(styles.tr, styles.thead)} role="row">
                    <span role="columnheader">{trans("creatorHome.columns.campaign")}</span>
                    <span role="columnheader">{trans("creatorHome.columns.brand")}</span>
                    <span role="columnheader">{trans("creatorHome.columns.card")}</span>
                    <span role="columnheader">{trans("creatorHome.columns.match")}</span>
                    <span role="columnheader" />
                  </div>
                  {items.map((i) => {
                    const total = bundleTotal(p.rate_card, i.campaign.content_types);
                    return (
                      <div key={i.match_score_id} className={styles.tr} role="row">
                        <span role="cell" className={common.textColumn}>
                          <strong>{i.campaign.title}</strong>
                          <span className={common.hint}>
                            {shortDate(i.campaign.starts_on)} – {shortDate(i.campaign.ends_on)}
                          </span>
                        </span>
                        <span role="cell">{i.campaign.brand_name}</span>
                        <span role="cell" className={common.numeric}>
                          {total !== null ? formatCurrency(total) : "—"}
                          {i.campaign.max_rate_inr !== null ? (
                            <span className={common.hint}>
                              {" "}
                              {trans("creatorHome.ofCap", {
                                cap: formatCurrency(i.campaign.max_rate_inr),
                              })}
                            </span>
                          ) : null}
                        </span>
                        <span role="cell">
                          <Badge className={styles.matchBadge}>
                            {percent(i.scores.reciprocal)}
                          </Badge>
                        </span>
                        <span role="cell" className={styles.right}>
                          {invitedCampaigns.has(i.campaign.id) ? (
                            <Badge className={common.badgeDestructive}>
                              {trans("creatorHome.invitedYou")}
                            </Badge>
                          ) : (
                            <Link
                              to={paths.dashboard.opportunityDetail(i.campaign.id)}
                              className={buttonVariants({ variant: "outline", size: "sm" })}
                            >
                              {trans("creatorHome.open")}
                            </Link>
                          )}
                        </span>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className={common.hint}>{trans("creatorHome.noMatches")}</p>
              )}
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("creatorHome.progressTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={styles.list}>
              {active.length ? (
                active.map((c) => <ProgressRow key={c.id} c={c} />)
              ) : (
                <p className={common.hint}>{trans("creatorHome.noProgress")}</p>
              )}
            </CardContent>
          </Card>
        </div>

        <aside className={common.stack}>
          <HealthCard p={p} />
          <MonthCard p={p} activeCount={active.length} now={now} />
        </aside>
      </div>
    </section>
  );
}

function WaitingRow({ p }: { p: ProposalSummary }) {
  const state = proposalState(p);
  const counter = p.status === "COUNTER_OFFER";
  return (
    <div className={styles.row}>
      <span className={styles.avatar} aria-hidden>
        {initials(p.brand.name)}
      </span>
      <span className={common.textColumn}>
        <strong>
          {trans(
            counter
              ? "creatorHome.countered"
              : p.initiated_by === "BRAND"
                ? "creatorHome.invited"
                : "creatorHome.replied",
            {
              brand: p.brand.name,
            },
          )}
        </strong>
        <span className={common.hint}>
          {[
            p.campaign.title,
            p.amount !== null
              ? trans("creatorHome.offered", { amount: formatCurrency(p.amount, p.currency) })
              : null,
            timeAgo(p.updated_at ?? p.created_at),
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </span>
      <span className={common.rowWrap}>
        {counter ? (
          <Badge className={stateBadgeClass(state)}>{trans(`proposals.state.${state}`)}</Badge>
        ) : null}
        {p.match !== null ? <Badge className={styles.matchBadge}>{percent(p.match)}</Badge> : null}
        <Link
          to={paths.dashboard.proposalDetail(p.id)}
          className={buttonVariants({ size: "sm", variant: counter ? "outline" : "default" })}
        >
          {counter ? trans("creatorHome.open") : trans("creatorHome.review")}
        </Link>
      </span>
    </div>
  );
}

function ProgressRow({ c }: { c: CollaborationSummary }) {
  return (
    <div className={styles.row}>
      <span className={styles.avatar} aria-hidden>
        {initials(c.brand.name)}
      </span>
      <span className={common.textColumn}>
        <strong>
          {c.brand.name} · {c.campaign.title}
        </strong>
        <span className={common.hint}>
          {[
            c.agreed_amount !== null ? formatCurrency(c.agreed_amount, c.currency) : null,
            c.ends_on ? trans("creatorHome.dueBy", { date: shortDate(c.ends_on) }) : null,
            trans(`collaborations.columns.${c.status}`),
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </span>
      <span className={common.rowWrap}>
        {c.agreement_status === "APPROVED" ? (
          <Badge className={common.badgeSuccess}>
            <CheckCircle2 data-icon="inline-start" />
            {trans("creatorHome.agreementApproved")}
          </Badge>
        ) : (
          <Badge className={common.badgeWarning}>{trans("creatorHome.agreementPending")}</Badge>
        )}
        <Link
          to={paths.dashboard.collaborationDetail(c.id)}
          className={buttonVariants({ variant: "outline", size: "sm" })}
        >
          {trans("creatorHome.open")}
        </Link>
      </span>
    </div>
  );
}

// Profile health: completeness, freshness of each connected account, platforms not connected.
function HealthCard({ p }: { p: CreatorProfile }) {
  const connected = new Set(p.social_accounts.map((a) => a.platform));
  const missing = [Platform.Instagram, Platform.YouTube, Platform.Bluesky].filter(
    (x) => !connected.has(x),
  );
  const fresh = p.social_accounts.filter(
    (a) => a.last_synced_at && Date.now() - Date.parse(a.last_synced_at) < 7 * 86_400_000,
  ).length;
  const freshShare = p.social_accounts.length ? fresh / p.social_accounts.length : 0;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader className={styles.cardHeadRow}>
        <CardTitle className={common.cardTitleWithIcon}>
          <Activity className={common.iconMuted} aria-hidden />
          {trans("creatorHome.health.title")}
        </CardTitle>
        <Badge className={p.is_discoverable ? common.badgeSuccess : common.badgeWarning}>
          {p.is_discoverable
            ? trans("creatorHome.health.discoverable")
            : trans("creatorHome.health.hidden")}
        </Badge>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        <Meter label={trans("creatorHome.health.complete")} value={p.completeness.score} />
        <Meter label={trans("creatorHome.health.upToDate")} value={freshShare} />
        <div className={styles.accounts}>
          {p.social_accounts.map((a) => {
            const expired =
              a.status === SocialAccountStatus.Expired ||
              (a.token_expires_at !== null &&
                Date.parse(a.token_expires_at) < Date.now() + 7 * 86_400_000);
            return (
              <p key={a.id} className={styles.account}>
                <span className={common.row}>
                  {expired ? (
                    <TriangleAlert
                      className={mergeClassProp(common.iconSmall, styles.warn)}
                      aria-hidden
                    />
                  ) : (
                    <CheckCircle2
                      className={mergeClassProp(common.iconSmall, common.iconSuccess)}
                      aria-hidden
                    />
                  )}
                  <PlatformIcon platform={a.platform} />
                  {expired
                    ? trans("creatorHome.health.expires", { date: shortDate(a.token_expires_at) })
                    : trans("creatorHome.health.synced", { when: timeAgo(a.last_synced_at) })}
                </span>
                {expired ? (
                  <Link to={paths.dashboard.creatorSetup.accounts} className={styles.reconnect}>
                    {trans("creatorHome.health.reconnect")}
                  </Link>
                ) : null}
              </p>
            );
          })}
          {missing.map((m) => (
            <p key={m} className={styles.account}>
              <span className={mergeClassProp(common.row, common.hint)}>
                <Circle className={common.iconSmall} aria-hidden />
                {trans("creatorHome.health.connect", {
                  platform: trans(`creatorView.platformName.${m}`),
                })}
              </span>
              <span className={common.hint}>{trans("creatorHome.health.optional")}</span>
            </p>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function MonthCard({ p, activeCount, now }: { p: CreatorProfile; activeCount: number; now: Date }) {
  const blocked = p.availability.filter(
    (a) =>
      a.status === AvailabilityStatus.Unavailable &&
      (sameMonth(a.start_date, now) || sameMonth(a.end_date, now)),
  );
  const slots = p.preferences.max_campaigns_month;
  const rows: [string, string][] = [
    [
      trans("creatorHome.month.slots"),
      slots
        ? trans("creatorHome.month.slotsValue", { used: activeCount, total: slots })
        : trans("creatorHome.month.slotsUnset"),
    ],
    [
      trans("creatorHome.month.blocked"),
      blocked.length
        ? blocked.map((b) => `${shortDate(b.start_date)} – ${shortDate(b.end_date)}`).join(", ")
        : trans("creatorHome.month.noBlocked"),
    ],
    [
      trans("creatorHome.month.reply"),
      p.preferences.responds_within_hours
        ? trans("creatorHome.month.replyValue", { h: p.preferences.responds_within_hours })
        : trans("creatorHome.month.replyUnset"),
    ],
    [
      trans("creatorHome.month.floor"),
      p.preferences.min_rate_inr !== null
        ? trans("creatorHome.month.floorValue", {
            amount: formatCurrency(p.preferences.min_rate_inr),
          })
        : trans("creatorHome.month.floorUnset"),
    ],
  ];
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <CalendarDays className={common.iconMuted} aria-hidden />
          {trans("creatorHome.month.title")}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <dl className={styles.facts}>
          {rows.map(([label, value]) => (
            <div key={label} className={styles.fact}>
              <dt className={styles.factLabel}>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
        <Link
          to={paths.dashboard.myAvailability}
          className={mergeClassProp(common.link, styles.edit)}
        >
          {trans("creatorHome.month.edit")}
        </Link>
      </CardContent>
    </Card>
  );
}

function Meter({ label, value }: { label: string; value: number }) {
  return (
    <div className={styles.meter}>
      <span className={common.hint}>{label}</span>
      <Progress value={Math.round(value * 100)} className={styles.meterBar} />
      <span className={common.numeric}>{percent(value)}</span>
    </div>
  );
}

function Stat({
  icon,
  label,
  value,
  note,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  note: string;
}) {
  return (
    <div className={styles.stat}>
      <span className={mergeClassProp(common.row, common.hint)}>
        {icon}
        {label}
      </span>
      <span className={styles.statValue}>{value}</span>
      <span className={mergeClassProp(common.hint, styles.statNote)}>{note}</span>
    </div>
  );
}

export { CreatorPortalPage as Component };

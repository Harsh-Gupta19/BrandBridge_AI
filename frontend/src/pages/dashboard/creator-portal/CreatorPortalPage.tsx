import {
  Activity,
  ArrowRight,
  CalendarDays,
  CheckCircle2,
  FileSignature,
  Circle,
  CircleAlert,
  Clock,
  Handshake,
  Inbox,
  Sparkles,
  Wallet,
} from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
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
import { plural } from "@/utils/plural";
import { timeAgo } from "@/utils/timeAgo";

import { MatchBadge } from "../campaigns/discovery/DualScore";
import { initials, percent } from "../campaigns/discovery/format";
import { proposalState, stateBadgeClass } from "../proposals/proposalState";
import styles from "./CreatorPortalPage.module.scss";

const STRONG = 0.7;
/** The feed is read whole so the counts are real; the table shows only the best few. */
const FEED_SIZE = 50;
const TOP_MATCHES = 3;
const WEEK_MS = 7 * 86_400_000;
const ACTIVE = new Set(["ACTIVE", "IN_PRODUCTION", "IN_REVIEW"]);

function greeting(now: Date) {
  const h = now.getHours();
  return h < 12 ? "morning" : h < 17 ? "afternoon" : "evening";
}

/** "Kabita Singh" -> "Kabita": the greeting uses the first name, like the mockup. */
function firstName(name: string) {
  return name.trim().split(/\s+/)[0] || name;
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
  const feed = useApi((signal) => recommendationService.opportunities(signal, FEED_SIZE), {
    immediate: true,
  });
  const leftOut = useApi((signal) => recommendationService.leftOut(signal), { immediate: true });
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
              ? trans("creatorHome.title", { name: firstName(p.display_name) })
              : trans("creatorHome.titleNew")}
          </h1>
        </header>
        <Card className={common.cardRoomy}>
          <CardContent>
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Sparkles />
                </EmptyMedia>
                <EmptyTitle>{trans("creatorHome.unpublishedTitle")}</EmptyTitle>
                <EmptyDescription>{trans("creatorHome.unpublished")}</EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Progress
                  value={Math.round((p?.completeness.score ?? 0) * 100)}
                  className={common.successBar}
                  aria-label={trans("creatorHome.health.complete")}
                />
                <Link to={paths.dashboard.creatorSetup.root} className={buttonVariants()}>
                  {trans("creatorHome.continueSetup")}
                </Link>
              </EmptyContent>
            </Empty>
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
  // A drafted agreement I have not approved yet is also waiting on me (the menu badge
  // counts it), so the page must not say "all caught up" while one exists.
  const toApprove = collabs.filter(
    (c) =>
      c.status !== "CANCELLED" &&
      Boolean(c.agreement_version) &&
      c.agreement_status !== "APPROVED" &&
      !c.creator_approved_at,
  );
  const booked = collabs
    .filter((c) => c.status !== "CANCELLED" && sameMonth(c.created_at, now))
    .reduce((sum, c) => sum + (c.agreed_amount ?? 0), 0);
  const items = feed.data?.items ?? [];
  const strong = items.filter((i) => (i.scores.reciprocal ?? 0) >= STRONG).length;
  const slots = p.preferences.max_campaigns_month;
  // A campaign the brand invited me to: the table row opens that invitation, not the feed item.
  const invitationByCampaign = new Map(
    waiting.filter((x) => x.initiated_by === "BRAND").map((x) => [x.campaign.id, x.id]),
  );
  const counters = waiting.length - invitations;
  const belowFloor = leftOut.data?.by_rule.BUDGET ?? 0;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <span className={common.pageEyebrow}>
            {now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}
          </span>
          <h1 className={common.pageTitle}>
            {trans(`creatorHome.greeting.${greeting(now)}`, { name: firstName(p.display_name) })}
          </h1>
          <p className={common.pageDescription}>
            {[
              waiting.length === 0
                ? toApprove.length === 0
                  ? trans("creatorHome.summary.caughtUp")
                  : null
                : waiting.length === 1
                  ? trans("creatorHome.summary.waitingOne")
                  : trans("creatorHome.summary.waiting", { n: waiting.length }),
              toApprove.length
                ? plural(
                    toApprove.length,
                    "creatorHome.summary.agreementsOne",
                    "creatorHome.summary.agreements",
                  )
                : null,
              trans(
                p.completeness.score >= 0.9
                  ? "creatorHome.summary.healthy"
                  : "creatorHome.summary.improve",
              ),
              strong === 1
                ? trans("creatorHome.summary.matchesOne")
                : strong
                  ? trans("creatorHome.summary.matches", { n: strong })
                  : null,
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
          note={
            [
              invitations === 1
                ? trans("creatorHome.stats.invitationOne")
                : invitations
                  ? trans("creatorHome.stats.invitations", { n: invitations })
                  : null,
              counters === 1
                ? trans("creatorHome.stats.counterOne")
                : counters
                  ? trans("creatorHome.stats.counters", { n: counters })
                  : null,
            ]
              .filter(Boolean)
              .join(" · ") || trans("creatorHome.stats.nothingWaiting")
          }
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
          value={feed.data ? String(items.length) : "—"}
          note={
            feed.error
              ? trans("creatorHome.feedUnavailable")
              : !feed.data
                ? trans("creatorHome.feedLoading")
                : trans("creatorHome.stats.matchesNote", { n: strong })
          }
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
              ) : toApprove.length ? (
                <p className={styles.caughtUp}>
                  <FileSignature className={common.iconWarning} aria-hidden />
                  {plural(
                    toApprove.length,
                    "creatorHome.agreementsWaitingOne",
                    "creatorHome.agreementsWaiting",
                  )}
                </p>
              ) : (
                <p className={styles.caughtUp}>
                  <CheckCircle2 className={common.iconSuccess} aria-hidden />
                  {trans("creatorHome.caughtUp")}
                </p>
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
                  {items.slice(0, TOP_MATCHES).map((i) => {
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
                          {invitationByCampaign.has(i.campaign.id) ? (
                            <Link
                              to={paths.dashboard.proposalDetail(
                                invitationByCampaign.get(i.campaign.id) ?? "",
                              )}
                            >
                              <Badge className={common.badgeDestructive}>
                                {trans("creatorHome.invitedYou")}
                              </Badge>
                            </Link>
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
                <p className={common.hint}>
                  {trans(
                    feed.error
                      ? "creatorHome.feedUnavailable"
                      : feed.isLoading
                        ? "creatorHome.feedLoading"
                        : "creatorHome.noMatches",
                  )}
                </p>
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
          <MonthCard p={p} activeCount={active.length} now={now} belowFloor={belowFloor} />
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
              ? p.initiated_by === "CREATOR"
                ? "creatorHome.countered"
                : "creatorHome.newOffer"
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
        {p.match !== null ? <MatchBadge value={p.match} /> : null}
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

// Profile health: completeness, how fresh each connected account's numbers are, and the
// platforms not connected yet. An ended connection is the red row; one ending soon is amber.
function HealthCard({ p }: { p: CreatorProfile }) {
  const now = Date.now();
  const connected = new Set(p.social_accounts.map((a) => a.platform));
  const missing = [Platform.Instagram, Platform.YouTube, Platform.Bluesky].filter(
    (x) => !connected.has(x),
  );
  // The numbers' own date: the last sync, or when the stored numbers were read.
  const readAt = (a: CreatorProfile["social_accounts"][number]) =>
    a.last_synced_at ?? a.metrics?.captured_at ?? null;
  const fresh = p.social_accounts.filter((a) => {
    const at = readAt(a);
    return at !== null && now - Date.parse(at) < WEEK_MS;
  }).length;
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
            const platform = trans(`creatorView.platformName.${a.platform}`);
            const ends = a.token_expires_at ? Date.parse(a.token_expires_at) : null;
            const expired =
              a.status === SocialAccountStatus.Expired || (ends !== null && ends <= now);
            const failed = a.status === SocialAccountStatus.Failed;
            const expiring = !expired && ends !== null && ends < now + WEEK_MS;
            const at = readAt(a);
            return (
              <p key={a.id} className={styles.account}>
                <span className={mergeClassProp(common.row, (expired || failed) && styles.bad)}>
                  {expired || failed ? (
                    <CircleAlert className={common.icon} aria-hidden />
                  ) : expiring ? (
                    <Clock className={common.iconWarning} aria-hidden />
                  ) : (
                    <CheckCircle2 className={common.iconSuccess} aria-hidden />
                  )}
                  {expired
                    ? trans("creatorHome.health.expired", { platform })
                    : failed
                      ? trans("creatorHome.health.failed", { platform })
                      : expiring
                        ? trans("creatorHome.health.expires", {
                            platform,
                            date: shortDate(a.token_expires_at),
                          })
                        : at
                          ? trans("creatorHome.health.synced", { platform, when: timeAgo(at) })
                          : trans("creatorHome.health.neverSynced", { platform })}
                </span>
                {expired || failed || expiring ? (
                  <Link to={paths.dashboard.myProfileTab("accounts")} className={styles.reconnect}>
                    {trans("creatorHome.health.reconnect")}
                  </Link>
                ) : null}
              </p>
            );
          })}
          {missing.map((m) => (
            <p key={m} className={styles.account}>
              <Link
                to={paths.dashboard.creatorSetup.connect(m)}
                className={mergeClassProp(common.row, styles.connect)}
              >
                <Circle className={common.iconMuted} aria-hidden />
                {trans("creatorHome.health.connect", {
                  platform: trans(`creatorView.platformName.${m}`),
                })}
              </Link>
              <span className={common.hint}>{trans("creatorHome.health.optional")}</span>
            </p>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function MonthCard({
  p,
  activeCount,
  now,
  belowFloor,
}: {
  p: CreatorProfile;
  activeCount: number;
  now: Date;
  /** Open campaigns my floor (or an unpriced format) kept out of the feed. */
  belowFloor: number;
}) {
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
      p.preferences.min_rate_inr === null
        ? trans("creatorHome.month.floorUnset")
        : belowFloor
          ? trans("creatorHome.month.floorBelow", {
              amount: formatCurrency(p.preferences.min_rate_inr),
              n: belowFloor,
            })
          : trans("creatorHome.month.floorValue", {
              amount: formatCurrency(p.preferences.min_rate_inr),
            }),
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
      <Progress value={Math.round(value * 100)} className={common.successBar} aria-label={label} />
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

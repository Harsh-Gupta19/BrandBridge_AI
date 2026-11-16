import {
  ArrowDownLeft,
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  Megaphone,
  Scale,
  Wallet,
  ArrowLeftRight,
  GitBranch,
  Search,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuthStore } from "@/features/auth/authStore";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { proposalService } from "@/services/Proposals/proposalService";
import type { ProposalSummary, Side } from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { MatchBadge } from "../campaigns/discovery/DualScore";
import { initials, percent } from "../campaigns/discovery/format";
import { lastMove, proposalState, stateBadgeClass } from "./proposalState";
import styles from "./ProposalsPage.module.scss";

type Tab = "all" | "needsMe" | "waiting" | "closed";
type Direction = "any" | "outgoing" | "incoming";
const ALL = "all";

function tabOf(p: ProposalSummary): Exclude<Tab, "all"> {
  if (p.waiting_on === "ME") return "needsMe";
  if (p.waiting_on === "THEM") return "waiting";
  return "closed";
}

// C03 · Proposals: every deal in progress, sent and received, in one table. Tabs by who has to
// act; who started it is a column. A brand sees the same list across its campaigns.
export function ProposalsPage() {
  const role = useAuthStore((state) => state.activeRole);
  const side: Side = role === "BRAND" ? "BRAND" : "CREATOR";
  const [tab, setTab] = useState<Tab>("all");
  const [query, setQuery] = useState("");
  const [direction, setDirection] = useState<Direction>("any");
  const [campaignId, setCampaignId] = useState<string>(ALL);
  const list = useApi((signal) => proposalService.list(signal, "all"), { immediate: true });
  const campaigns = useApi((signal) => campaignService.listMine(signal), {
    immediate: role === "BRAND",
  });

  const mine = useMemo(
    () =>
      (list.data?.items ?? []).filter(
        (p) => p.my_side === side && (campaignId === ALL || p.campaign.id === campaignId),
      ),
    [list.data, side, campaignId],
  );
  const counts = useMemo(() => {
    const c = { all: mine.length, needsMe: 0, waiting: 0, closed: 0 };
    for (const p of mine) c[tabOf(p)] += 1;
    return c;
  }, [mine]);
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return mine.filter((p) => {
      if (tab !== "all" && tabOf(p) !== tab) return false;
      if (direction !== "any" && p.box !== direction) return false;
      if (!q) return true;
      const other = side === "BRAND" ? p.creator.name : p.brand.name;
      return p.campaign.title.toLowerCase().includes(q) || other.toLowerCase().includes(q);
    });
  }, [mine, tab, direction, query, side]);

  if (list.error) return <ErrorScreen error={list.error} onRetry={() => void list.execute()} />;
  if (!list.data) return <PageLoader />;

  const directionLabel = (box: "incoming" | "outgoing") =>
    trans(`proposals.direction.${side}.${box}`);
  const isBrand = side === "BRAND";
  const campaign = (campaigns.data ?? []).find((c) => c.id === campaignId);
  const committed = mine
    .filter((p) => p.status === "ACCEPTED")
    .reduce((sum, p) => sum + (p.amount ?? 0), 0);
  const inPlay = mine
    .filter((p) => p.waiting_on !== "NOBODY")
    .reduce((sum, p) => sum + (p.amount ?? 0), 0);
  const decide = mine.find((p) => p.waiting_on === "ME") ?? null;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>{trans("proposals.title")}</h1>
          <p className={common.pageDescription}>
            {isBrand
              ? [
                  trans("proposals.brand.count", { count: mine.length }),
                  trans("proposals.brand.needDecision", { n: counts.needsMe }),
                  campaign?.budget_max
                    ? trans("proposals.brand.committedOf", {
                        committed: formatCurrency(committed),
                        budget: formatCurrency(campaign.budget_max),
                      })
                    : trans("proposals.brand.committed", { committed: formatCurrency(committed) }),
                ].join(" · ")
              : trans("proposals.subtitle", { count: mine.length })}
          </p>
        </div>
        {side === "CREATOR" ? (
          <Link
            to={paths.dashboard.opportunities}
            className={buttonVariants({ variant: "outline" })}
          >
            <Sparkles data-icon="inline-start" />
            {trans("proposals.findOpportunities")}
          </Link>
        ) : (
          <Link to={paths.dashboard.campaigns} className={buttonVariants({ variant: "outline" })}>
            <Sparkles data-icon="inline-start" />
            {trans("proposals.findCreators")}
          </Link>
        )}
      </header>

      <div className={isBrand ? styles.brandLayout : undefined}>
        <Card className={styles.tableCard}>
          <div className={styles.toolbar}>
            <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)}>
              <TabsList>
                {(["all", "needsMe", "waiting", "closed"] as const).map((t) => (
                  <TabsTrigger key={t} value={t}>
                    {trans(`proposals.tabs.${t}`)}
                    <span className={styles.tabCount}>{counts[t]}</span>
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
            <div className={styles.toolbarRight}>
              {isBrand ? (
                <Select value={campaignId} onValueChange={setCampaignId}>
                  <SelectTrigger
                    className={styles.campaignSelect}
                    aria-label={trans("proposals.brand.campaign")}
                  >
                    <Megaphone data-icon="inline-start" />
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={ALL}>{trans("proposals.brand.allCampaigns")}</SelectItem>
                    {(campaigns.data ?? []).map((c) => (
                      <SelectItem key={c.id} value={c.id}>
                        {c.title}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              ) : null}
              <span className={styles.search}>
                <Search
                  className={mergeClassProp(common.iconSmall, styles.searchIcon)}
                  aria-hidden
                />
                <Input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={trans(`proposals.filterPlaceholder.${side}`)}
                  aria-label={trans(`proposals.filterPlaceholder.${side}`)}
                  className={styles.searchInput}
                />
              </span>
              <Select value={direction} onValueChange={(value) => setDirection(value as Direction)}>
                <SelectTrigger
                  className={styles.directionSelect}
                  aria-label={trans("proposals.columns.direction")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="any">{trans("proposals.anyDirection")}</SelectItem>
                  <SelectItem value="outgoing">{directionLabel("outgoing")}</SelectItem>
                  <SelectItem value="incoming">{directionLabel("incoming")}</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          {rows.length ? (
            <div className={styles.table} role="table">
              <div
                className={mergeClassProp(styles.tr, isBrand && styles.trBrand, styles.thead)}
                role="row"
              >
                <span role="columnheader">{trans(`proposals.columns.campaign.${side}`)}</span>
                <span role="columnheader">{trans("proposals.columns.direction")}</span>
                <span role="columnheader">{trans("proposals.columns.state")}</span>
                <span role="columnheader" className={styles.right}>
                  {trans("proposals.columns.amount")}
                </span>
                {isBrand ? (
                  <span role="columnheader" className={styles.right}>
                    {trans("proposals.columns.match")}
                  </span>
                ) : null}
                <span role="columnheader">{trans("proposals.columns.lastMove")}</span>
                <span role="columnheader" />
              </div>
              {rows.map((p) => (
                <ProposalRow
                  key={p.id}
                  proposal={p}
                  directionLabel={directionLabel(p.box)}
                  showMatch={isBrand}
                />
              ))}
            </div>
          ) : (
            <div className={styles.empty}>
              <p className={common.hint}>
                {mine.length ? trans("proposals.noneInTab") : trans(`proposals.empty.${side}`)}
              </p>
              {!mine.length && side === "CREATOR" ? (
                <Link
                  to={paths.dashboard.opportunities}
                  className={buttonVariants({ variant: "default", size: "sm" })}
                >
                  {trans("proposals.findOpportunities")}
                </Link>
              ) : null}
            </div>
          )}
        </Card>
        {isBrand ? (
          <aside className={common.stack}>
            <DecideCard p={decide} />
            <BudgetCard
              committed={committed}
              inPlay={inPlay}
              budget={campaign?.budget_max ?? null}
            />
            <AcceptanceCard items={mine} />
          </aside>
        ) : null}
      </div>
      {isBrand ? (
        <p className={common.hint}>{trans("proposals.brand.footnote")}</p>
      ) : (
        <div className={styles.explainers}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <GitBranch className={common.iconMuted} aria-hidden />
                {trans("proposals.how.title")}
              </CardTitle>
              <CardDescription>{trans("proposals.how.body")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <ol className={styles.flow}>
                {(["draft", "sent", "countered", "final"] as const).map((step, i) => (
                  <li key={step} className={styles.flowStep}>
                    {i > 0 ? (
                      <ArrowRight
                        className={mergeClassProp(common.iconSmall, common.iconMuted)}
                        aria-hidden
                      />
                    ) : null}
                    <span className={common.stackSmall}>
                      <span className={styles.flowBadges}>
                        {step === "final" ? (
                          <>
                            <Badge className={common.badgeSuccess}>
                              {trans("proposals.how.accepted")}
                            </Badge>
                            <Badge className={common.badgeDestructive}>
                              {trans("proposals.how.declined")}
                            </Badge>
                            <Badge variant="outline">{trans("proposals.how.withdrawn")}</Badge>
                          </>
                        ) : (
                          <Badge
                            variant={step === "draft" ? "outline" : undefined}
                            className={
                              step === "sent"
                                ? common.badgeWarning
                                : step === "countered"
                                  ? common.badgeDestructive
                                  : undefined
                            }
                          >
                            {trans(`proposals.how.${step}`)}
                          </Badge>
                        )}
                      </span>
                      <span className={common.hint}>{trans(`proposals.how.${step}Note`)}</span>
                    </span>
                  </li>
                ))}
              </ol>
              <p className={mergeClassProp(common.hint, common.row)}>
                <ShieldCheck className={common.iconSmall} aria-hidden />
                {trans("proposals.how.refused")}
              </p>
            </CardContent>
          </Card>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <ArrowLeftRight className={common.iconMuted} aria-hidden />
                {trans(`proposals.sameScreen.title.${side}`)}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <p className={common.mutedText}>{trans(`proposals.sameScreen.body.${side}`)}</p>
              <p className={mergeClassProp(common.hint, common.row)}>
                <ArrowUpRight className={common.iconSmall} aria-hidden />
                {trans(`proposals.direction.BRAND.outgoing`)}
                {" · "}
                <ArrowDownLeft className={common.iconSmall} aria-hidden />
                {trans(`proposals.direction.BRAND.incoming`)}
              </p>
              <p className={common.hint}>{trans("proposals.sameScreen.note")}</p>
            </CardContent>
          </Card>
        </div>
      )}
    </section>
  );
}

// E06 · "Decide on X": the first proposal waiting on the brand, its versions and the moves.
function DecideCard({ p }: { p: ProposalSummary | null }) {
  if (!p)
    return (
      <Card className={common.cardRoomy}>
        <CardContent className={common.stackSmall}>
          <span className={common.cardTitleWithIcon}>
            <Scale className={common.iconMuted} aria-hidden />
            {trans("proposals.brand.nothingTitle")}
          </span>
          <p className={common.hint}>{trans("proposals.brand.nothingBody")}</p>
        </CardContent>
      </Card>
    );
  const to = paths.dashboard.proposalDetail(p.id);
  const changed = p.opening_amount !== null && p.opening_amount !== p.amount;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader className={styles.cardHeadRow}>
        <CardTitle className={common.cardTitleWithIcon}>
          <Scale className={common.iconMuted} aria-hidden />
          {trans("proposals.brand.decideOn", { name: p.creator.name })}
        </CardTitle>
        <Badge className={common.badgeDestructive}>{trans("proposals.state.needsYou")}</Badge>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        <div className={styles.who}>
          <span className={styles.avatar} aria-hidden>
            {initials(p.creator.name)}
          </span>
          <span className={common.textColumn}>
            <strong>{p.creator.name}</strong>
            <span className={common.hint}>
              {p.campaign.title}
              {p.match !== null
                ? ` · ${trans("proposals.brand.matchShort", { value: percent(p.match) })}`
                : ""}
            </span>
          </span>
        </div>
        <dl className={styles.versionsBox}>
          {changed ? (
            <div className={common.rowBetween}>
              <dt className={common.hint}>{trans("proposals.brand.opening")}</dt>
              <dd className={common.numeric}>
                {formatCurrency(p.opening_amount ?? 0, p.currency)}
              </dd>
            </div>
          ) : null}
          <div className={common.rowBetween}>
            <dt>{trans("proposals.brand.latest", { n: p.current_version })}</dt>
            <dd className={mergeClassProp(common.numeric, styles.amount)}>
              {p.amount !== null ? formatCurrency(p.amount, p.currency) : "—"}
            </dd>
          </div>
        </dl>
        <div className={common.rowWrap}>
          <Link to={to} className={buttonVariants({ size: "sm" })}>
            {trans("proposals.brand.review")}
          </Link>
          <span className={common.hint}>{trans("proposals.brand.reviewHint")}</span>
        </div>
      </CardContent>
    </Card>
  );
}

// E06 · Budget: committed (accepted), in play (open) and what is left.
function BudgetCard({
  committed,
  inPlay,
  budget,
}: {
  committed: number;
  inPlay: number;
  budget: number | null;
}) {
  const share = (v: number) => (budget ? Math.round((v / budget) * 100) : null);
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <Wallet className={common.iconMuted} aria-hidden />
          {trans("proposals.brand.budget")}
        </CardTitle>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        {budget ? (
          <span className={styles.budgetBar} aria-hidden>
            <span
              className={styles.budgetCommitted}
              style={{ width: `${Math.min(100, (committed / budget) * 100)}%` }}
            />
            <span
              className={styles.budgetInPlay}
              style={{ width: `${Math.min(100, (inPlay / budget) * 100)}%` }}
            />
          </span>
        ) : null}
        <dl className={styles.budgetRows}>
          <div className={common.rowBetween}>
            <dt className={common.row}>
              <span className={mergeClassProp(styles.dot, styles.dotCommitted)} aria-hidden />
              {trans("proposals.brand.committedRow")}
            </dt>
            <dd className={common.numeric}>
              {formatCurrency(committed)}
              {share(committed) !== null ? ` · ${share(committed)}%` : ""}
            </dd>
          </div>
          <div className={common.rowBetween}>
            <dt className={common.row}>
              <span className={mergeClassProp(styles.dot, styles.dotInPlay)} aria-hidden />
              {trans("proposals.brand.inPlay")}
            </dt>
            <dd className={common.numeric}>
              {formatCurrency(inPlay)}
              {share(inPlay) !== null ? ` · ${share(inPlay)}%` : ""}
            </dd>
          </div>
          {budget ? (
            <div className={common.rowBetween}>
              <dt className={common.row}>
                <span className={styles.dot} aria-hidden />
                {trans("proposals.brand.unallocated")}
              </dt>
              <dd className={common.numeric}>
                {formatCurrency(Math.max(0, budget - committed - inPlay))}
              </dd>
            </div>
          ) : null}
        </dl>
        <p className={common.hint}>
          {budget
            ? trans("proposals.brand.budgetNote", { budget: formatCurrency(budget) })
            : trans("proposals.brand.pickCampaign")}
        </p>
      </CardContent>
    </Card>
  );
}

// E06 · Acceptance rate of the brand's own invitations in this list.
function AcceptanceCard({ items }: { items: ProposalSummary[] }) {
  const invites = items.filter((p) => p.initiated_by === "BRAND");
  const closed = invites.filter((p) => p.waiting_on === "NOBODY");
  const accepted = closed.filter((p) => p.status === "ACCEPTED").length;
  const rate = closed.length ? accepted / closed.length : null;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <BarChart3 className={common.iconMuted} aria-hidden />
          {trans("proposals.brand.acceptance")}
        </CardTitle>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        <div className={common.rowBetween}>
          <MatchBadge value={rate} />
          <span className={common.hint}>
            {trans("proposals.brand.acceptanceLine", {
              accepted,
              closed: closed.length,
              open: invites.length - closed.length,
            })}
          </span>
        </div>
        <p className={common.hint}>{trans("proposals.brand.acceptanceNote")}</p>
      </CardContent>
    </Card>
  );
}

function ProposalRow({
  proposal: p,
  directionLabel,
  showMatch,
}: {
  proposal: ProposalSummary;
  directionLabel: string;
  showMatch: boolean;
}) {
  const other = p.my_side === "BRAND" ? p.creator.name : p.brand.name;
  const state = proposalState(p);
  const move = lastMove(p);
  const actor = move.actor === p.my_side ? trans("proposals.you") : other;
  const needsMe = p.waiting_on === "ME";
  const closed = p.waiting_on === "NOBODY" && state !== "accepted";
  const to = paths.dashboard.proposalDetail(p.id);
  return (
    <div
      className={mergeClassProp(
        styles.tr,
        showMatch && styles.trBrand,
        needsMe && styles.trNeedsMe,
      )}
      role="row"
    >
      <span role="cell" className={styles.who}>
        <span className={styles.avatar} aria-hidden>
          {initials(other)}
        </span>
        <span className={common.textColumn}>
          <Link to={to} className={styles.title}>
            {p.campaign.title}
          </Link>
          <span className={common.hint}>{other}</span>
        </span>
      </span>
      <span role="cell" className={mergeClassProp(common.row, common.mutedText)}>
        {p.box === "outgoing" ? (
          <ArrowUpRight className={common.iconSmall} aria-hidden />
        ) : (
          <ArrowDownLeft className={common.iconSmall} aria-hidden />
        )}
        {directionLabel}
      </span>
      <span role="cell">
        <Badge
          variant={stateBadgeClass(state) ? undefined : "outline"}
          className={stateBadgeClass(state)}
        >
          {trans(`proposals.state.${state}`)}
        </Badge>
      </span>
      <span
        role="cell"
        className={mergeClassProp(
          common.numeric,
          styles.right,
          styles.amount,
          closed && styles.amountClosed,
        )}
      >
        {p.opening_amount !== null && p.amount !== null && p.opening_amount !== p.amount ? (
          <span className={styles.openingAmount}>
            {formatCurrency(p.opening_amount, p.currency)} →{" "}
          </span>
        ) : null}
        {p.amount !== null ? formatCurrency(p.amount, p.currency) : trans("proposals.noAmount")}
      </span>
      {showMatch ? (
        <span role="cell" className={styles.right}>
          {p.match !== null ? <Badge className={styles.matchBadge}>{percent(p.match)}</Badge> : "—"}
        </span>
      ) : null}
      <span role="cell" className={common.textColumn}>
        <span>{trans(`proposals.moves.${move.verb}` as never, { name: actor })}</span>
        <span className={common.hint}>{timeAgo(p.updated_at ?? p.created_at)}</span>
      </span>
      <span role="cell" className={styles.right}>
        <Link
          to={to}
          className={buttonVariants({ variant: needsMe ? "default" : "outline", size: "sm" })}
        >
          {needsMe ? trans("proposals.reply") : trans("proposals.open")}
        </Link>
      </span>
    </div>
  );
}

export { ProposalsPage as Component };

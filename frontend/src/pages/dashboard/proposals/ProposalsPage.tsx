import {
  ArrowDownLeft,
  ArrowLeftRight,
  ArrowRight,
  ArrowUpDown,
  ArrowUpRight,
  BarChart3,
  Check,
  Clock,
  Download,
  FileText,
  GitBranch,
  Info,
  Lock,
  type LucideIcon,
  Megaphone,
  Repeat,
  Scale,
  Search,
  ShieldCheck,
  Sparkles,
  Wallet,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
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
import { creatorService } from "@/services/Creators/creatorService";
import { proposalService } from "@/services/Proposals/proposalService";
import type { ProposalSummary, Side } from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { initials, percent } from "../campaigns/discovery/format";
import { exportProposalsCsv } from "./exportCsv";
import { lastMove, proposalState, type StateKey, stateBadgeClass } from "./proposalState";
import styles from "./ProposalsPage.module.scss";

type Tab = "all" | "needsMe" | "waiting" | "closed";
type Direction = "any" | "outgoing" | "incoming";
type Sort = "needsMe" | "newest" | "match" | "amount";
const ALL = "all";

// A creator filters by who has to act; a brand's inbox (E06) leads with what needs a decision.
const TABS: Record<Side, Tab[]> = {
  CREATOR: ["all", "needsMe", "waiting", "closed"],
  BRAND: ["needsMe", "all", "closed"],
};

const STATE_ICON: Partial<Record<StateKey, LucideIcon>> = {
  needsYou: Repeat,
  countered: Repeat,
  waiting: Clock,
  youCountered: Clock,
  accepted: Check,
};

function tabOf(p: ProposalSummary): Exclude<Tab, "all"> {
  if (p.waiting_on === "ME") return "needsMe";
  if (p.waiting_on === "THEM") return "waiting";
  return "closed";
}

function time(p: ProposalSummary) {
  return Date.parse(p.updated_at ?? p.created_at ?? "") || 0;
}

// "10 Oct, 21:12": when the last move happened (E06 "Last move").
function stamp(iso: string | null) {
  return iso
    ? new Date(iso).toLocaleString(undefined, {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : "";
}

function sortRows(rows: ProposalSummary[], sort: Sort) {
  const byTime = (a: ProposalSummary, b: ProposalSummary) => time(b) - time(a);
  return [...rows].sort((a, b) => {
    if (sort === "match") return (b.match ?? -1) - (a.match ?? -1) || byTime(a, b);
    if (sort === "amount") return (b.amount ?? -1) - (a.amount ?? -1) || byTime(a, b);
    if (sort === "needsMe") {
      const rank = (p: ProposalSummary) => ["needsMe", "waiting", "closed"].indexOf(tabOf(p));
      return rank(a) - rank(b) || byTime(a, b);
    }
    return byTime(a, b);
  });
}

// C03 · Proposals (creator) and E06 · Proposals inbox (brand): every deal in progress, sent and
// received, in one table. Who started it is a column, not a separate screen. A brand sees the
// same list across its campaigns, with a campaign filter, the next decision and the budget.
export function ProposalsPage() {
  const role = useAuthStore((state) => state.activeRole);
  const side: Side = role === "BRAND" ? "BRAND" : "CREATOR";
  const isBrand = side === "BRAND";
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<Tab>("all");
  const [query, setQuery] = useState("");
  const [direction, setDirection] = useState<Direction>("any");
  const [sort, setSort] = useState<Sort>("needsMe");
  const campaignId = (isBrand && params.get("campaign")) || ALL;
  const list = useApi((signal) => proposalService.list(signal, "all"), { immediate: true });
  const campaigns = useApi((signal) => campaignService.listMine(signal), { immediate: isBrand });
  // C03 "locked while the profile is under 60 %": only a creator has a profile to finish.
  const profile = useApi((signal) => creatorService.getMine(signal), { immediate: !isBrand });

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
    const filtered = mine.filter((p) => {
      if (tab !== "all" && tabOf(p) !== tab) return false;
      if (isBrand) return true;
      if (direction !== "any" && p.box !== direction) return false;
      if (!q) return true;
      return p.campaign.title.toLowerCase().includes(q) || p.brand.name.toLowerCase().includes(q);
    });
    // A creator's list keeps the server's order: the latest move first.
    return isBrand ? sortRows(filtered, sort) : filtered;
  }, [mine, tab, direction, query, isBrand, sort]);

  if (list.error) return <ErrorScreen error={list.error} onRetry={() => void list.execute()} />;
  if (!list.data) return <PageLoader />;

  const directionLabel = (box: "incoming" | "outgoing") =>
    trans(`proposals.direction.${side}.${box}`);
  const campaign = (campaigns.data ?? []).find((c) => c.id === campaignId);
  const budgetOf = (id: string) =>
    (campaigns.data ?? []).find((c) => c.id === id)?.budget_max ?? null;
  const committedIn = (id: string) =>
    (list.data?.items ?? [])
      .filter((p) => p.my_side === side && p.campaign.id === id && p.status === "ACCEPTED")
      .reduce((sum, p) => sum + (p.amount ?? 0), 0);
  const committed = mine
    .filter((p) => p.status === "ACCEPTED")
    .reduce((sum, p) => sum + (p.amount ?? 0), 0);
  const inPlay = mine
    .filter((p) => p.waiting_on !== "NOBODY")
    .reduce((sum, p) => sum + (p.amount ?? 0), 0);
  const decide = sortRows(mine, "needsMe").find((p) => p.waiting_on === "ME") ?? null;
  const score = profile.data?.completeness.score ?? 0;
  const threshold = profile.data?.completeness.publish_threshold ?? 0.6;
  // No profile yet (the API answered 404) counts as locked too.
  const locked =
    !isBrand &&
    !mine.length &&
    profile.response !== undefined &&
    (!profile.data || score < threshold);
  const setCampaign = (id: string) =>
    setParams(id === ALL ? {} : { campaign: id }, { replace: true });

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          {isBrand && campaign ? (
            <Breadcrumb
              items={[
                { label: trans("proposals.title"), to: paths.dashboard.proposals },
                { label: campaign.title },
              ]}
            />
          ) : null}
          <h1 className={common.pageTitle}>{trans("proposals.title")}</h1>
          <p className={common.pageDescription}>
            {isBrand
              ? [
                  campaign
                    ? trans("proposals.brand.inCampaign", { count: mine.length })
                    : mine.length === 1
                      ? trans("proposals.brand.countOne")
                      : trans("proposals.brand.count", { count: mine.length }),
                  trans("proposals.brand.needDecision", { n: counts.needsMe }),
                  campaign?.budget_max
                    ? trans("proposals.brand.committedOf", {
                        committed: formatCurrency(committed),
                        budget: formatCurrency(campaign.budget_max),
                      })
                    : trans("proposals.brand.committed", { committed: formatCurrency(committed) }),
                ].join(" · ")
              : mine.length === 1
                ? trans("proposals.subtitleOne")
                : trans("proposals.subtitle", { count: mine.length })}
          </p>
        </div>
        {isBrand ? (
          <Button
            type="button"
            variant="outline"
            disabled={!rows.length}
            onClick={() => exportProposalsCsv(rows)}
          >
            <Download data-icon="inline-start" />
            {trans("proposals.export")}
          </Button>
        ) : (
          <Link
            to={paths.dashboard.opportunities}
            className={buttonVariants({ variant: "outline" })}
          >
            <Sparkles data-icon="inline-start" />
            {trans("proposals.findOpportunities")}
          </Link>
        )}
      </header>

      <div className={isBrand ? styles.brandLayout : undefined}>
        <Card className={styles.tableCard}>
          <div className={styles.toolbar}>
            <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)}>
              <TabsList>
                {TABS[side].map((t) => (
                  <TabsTrigger key={t} value={t}>
                    {trans(`proposals.tabs.${t}`)}
                    <span className={styles.tabCount}>{counts[t]}</span>
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
            {isBrand ? (
              <div className={styles.toolbarRight}>
                <Select value={campaignId} onValueChange={setCampaign}>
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
                <Select value={sort} onValueChange={(value) => setSort(value as Sort)}>
                  <SelectTrigger
                    className={styles.sortSelect}
                    aria-label={trans("proposals.sort.label")}
                  >
                    <ArrowUpDown data-icon="inline-start" />
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {(["needsMe", "newest", "match", "amount"] as const).map((s) => (
                      <SelectItem key={s} value={s}>
                        {trans(`proposals.sort.${s}`)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            ) : (
              <div className={styles.toolbarRight}>
                <span className={styles.search}>
                  <Search
                    className={mergeClassProp(common.iconSmall, styles.searchIcon)}
                    aria-hidden
                  />
                  <Input
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder={trans("proposals.filterPlaceholder.CREATOR")}
                    aria-label={trans("proposals.filterPlaceholder.CREATOR")}
                    className={styles.searchInput}
                  />
                </span>
                <Select
                  value={direction}
                  onValueChange={(value) => setDirection(value as Direction)}
                >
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
            )}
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
                <span role="columnheader" className={isBrand ? styles.right : undefined}>
                  {trans("proposals.columns.lastMove")}
                </span>
                {isBrand ? null : <span role="columnheader" />}
              </div>
              {rows.map((p) =>
                isBrand ? (
                  <BrandRow
                    key={p.id}
                    proposal={p}
                    directionLabel={directionLabel(p.box)}
                    showCampaign={campaignId === ALL}
                  />
                ) : (
                  <ProposalRow key={p.id} proposal={p} directionLabel={directionLabel(p.box)} />
                ),
              )}
            </div>
          ) : locked ? (
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Lock aria-hidden />
                </EmptyMedia>
                <EmptyTitle>
                  {trans("proposals.locked.title", { threshold: percent(threshold) })}
                </EmptyTitle>
                <EmptyDescription>
                  {trans("proposals.locked.body", {
                    score: percent(score),
                    threshold: percent(threshold),
                  })}
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Link to={paths.dashboard.creatorSetup.root} className={buttonVariants()}>
                  {trans("proposals.locked.cta")}
                </Link>
              </EmptyContent>
            </Empty>
          ) : mine.length ? (
            <Empty>
              <EmptyHeader>
                <EmptyTitle>
                  {tab === "needsMe"
                    ? trans("proposals.brand.nothingTitle")
                    : trans("proposals.noneInTab")}
                </EmptyTitle>
                {tab === "needsMe" ? (
                  <EmptyDescription>{trans("proposals.brand.nothingBody")}</EmptyDescription>
                ) : null}
              </EmptyHeader>
            </Empty>
          ) : (
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <FileText aria-hidden />
                </EmptyMedia>
                <EmptyTitle>{trans("proposals.emptyTitle")}</EmptyTitle>
                <EmptyDescription>{trans(`proposals.empty.${side}`)}</EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Link
                  to={isBrand ? paths.dashboard.campaigns : paths.dashboard.opportunities}
                  className={buttonVariants()}
                >
                  {trans(isBrand ? "proposals.findCreators" : "proposals.findOpportunities")}
                </Link>
              </EmptyContent>
            </Empty>
          )}
        </Card>
        {isBrand ? (
          <aside className={common.stack}>
            <DecideCard
              p={decide}
              budget={decide ? budgetOf(decide.campaign.id) : null}
              committed={decide ? committedIn(decide.campaign.id) : 0}
            />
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
        <p className={mergeClassProp(common.hint, common.row)}>
          <Info className={common.iconSmall} aria-hidden />
          {trans("proposals.brand.footnote")}
        </p>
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
                            {step === "countered" ? <Repeat data-icon="inline-end" /> : null}
                          </Badge>
                        )}
                      </span>
                      <span className={common.hint}>{trans(`proposals.how.${step}Note`)}</span>
                    </span>
                  </li>
                ))}
              </ol>
              <p className={mergeClassProp(common.hint, common.row, styles.flowNote)}>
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
              <p className={mergeClassProp(common.hint, common.rowWrap)}>
                <span className={common.row}>
                  <ArrowDownLeft className={common.iconSmall} aria-hidden />
                  {trans("proposals.direction.BRAND.incoming")}
                </span>
                <span aria-hidden>·</span>
                <span className={common.row}>
                  <ArrowUpRight className={common.iconSmall} aria-hidden />
                  {trans("proposals.direction.BRAND.outgoing")}
                </span>
              </p>
              <p className={common.hint}>{trans("proposals.sameScreen.note")}</p>
            </CardContent>
          </Card>
        </div>
      )}
    </section>
  );
}

// The state of one proposal as a badge: colour by who has to act, an icon for the open ones.
function StateBadge({ p, label }: { p: ProposalSummary; label?: string }) {
  const state = proposalState(p);
  const Icon = STATE_ICON[state];
  return (
    <Badge
      variant={stateBadgeClass(state) ? undefined : "outline"}
      className={stateBadgeClass(state)}
    >
      {Icon ? <Icon data-icon="inline-start" /> : null}
      {label ?? trans(`proposals.state.${state}`)}
    </Badge>
  );
}

function Amount({ p }: { p: ProposalSummary }) {
  const closed = p.waiting_on === "NOBODY" && p.status !== "ACCEPTED";
  return (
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
  );
}

// E06 · "Decide on X": the most recent proposal waiting on the brand, its first and latest
// offer, and the three answers. Each answer opens the thread on that move, where the accept
// dialog (C05) shows what is being agreed.
function DecideCard({
  p,
  budget,
  committed,
}: {
  p: ProposalSummary | null;
  budget: number | null;
  committed: number;
}) {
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
  const amount = p.amount !== null ? formatCurrency(p.amount, p.currency) : "—";
  const countered = p.current_version > 1;
  const firstBy = p.initiated_by === "BRAND" ? trans("proposals.you") : p.creator.name;
  const overBudget = budget !== null && p.amount !== null && committed + p.amount > budget;
  const share = budget && p.amount !== null ? `${Math.round((p.amount / budget) * 100)}%` : null;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader className={styles.cardHeadRow}>
        <CardTitle className={common.cardTitleWithIcon}>
          <Scale className={common.iconMuted} aria-hidden />
          {trans("proposals.brand.decideOn", { name: p.creator.name.split(" ")[0] })}
        </CardTitle>
        <Badge className={common.badgeDestructive}>{trans("proposals.state.needsYou")}</Badge>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        <Link to={paths.dashboard.proposalDetail(p.id)} className={styles.who}>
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
        </Link>
        <dl className={styles.versionsBox}>
          {countered ? (
            <div className={common.rowBetween}>
              <dt className={common.hint}>
                {trans("proposals.brand.versionFirst", { who: firstBy })}
              </dt>
              <dd className={common.numeric}>
                {p.opening_amount !== null ? formatCurrency(p.opening_amount, p.currency) : "—"}
              </dd>
            </div>
          ) : null}
          <div className={common.rowBetween}>
            <dt className={styles.amount}>
              {trans("proposals.brand.versionLatest", {
                n: p.current_version,
                who: p.creator.name,
              })}
            </dt>
            <dd className={mergeClassProp(common.numeric, styles.amount)}>{amount}</dd>
          </div>
        </dl>
        <p className={common.mutedText}>
          {[
            trans(countered ? "proposals.brand.decideCountered" : "proposals.brand.decideApplied", {
              name: p.creator.name.split(" ")[0],
              amount,
            }),
            share ? trans("proposals.brand.decideBudget", { share }) : "",
            p.match !== null
              ? trans("proposals.brand.decideMatch", { match: percent(p.match) })
              : "",
          ]
            .filter(Boolean)
            .join(" ")}
        </p>
        <div className={common.rowWrap}>
          {overBudget ? (
            <Button type="button" size="sm" disabled>
              <Check data-icon="inline-start" />
              {trans("proposals.brand.accept")}
            </Button>
          ) : (
            <Link
              to={paths.dashboard.proposalMove(p.id, "accept")}
              className={buttonVariants({ size: "sm" })}
            >
              <Check data-icon="inline-start" />
              {trans("proposals.brand.accept")}
            </Link>
          )}
          <Link
            to={paths.dashboard.proposalMove(p.id, "counter")}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            {trans("proposals.brand.counter")}
          </Link>
          <Link
            to={paths.dashboard.proposalMove(p.id, "decline")}
            className={mergeClassProp(
              buttonVariants({ variant: "ghost", size: "sm" }),
              styles.dangerAction,
            )}
          >
            {trans("proposals.brand.decline")}
          </Link>
        </div>
        {overBudget ? (
          <p className={mergeClassProp(common.hint, styles.warnText)}>
            {trans("proposals.brand.overBudget", { budget: formatCurrency(budget ?? 0) })}
          </p>
        ) : null}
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

// E06 · Acceptance rate: the share of the brand's own answered invitations that were accepted.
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
        {rate !== null ? (
          <div className={styles.rateRow}>
            <span className={common.hint}>{trans("proposals.brand.accepted")}</span>
            <span className={styles.rateBar} aria-hidden>
              <span className={styles.rateFill} style={{ width: `${Math.round(rate * 100)}%` }} />
            </span>
            <strong className={common.numeric}>{percent(rate)}</strong>
          </div>
        ) : null}
        <p className={common.hint}>
          {rate !== null
            ? trans("proposals.brand.acceptanceLine", {
                accepted,
                closed: closed.length,
                open: invites.length - closed.length,
              })
            : trans("proposals.brand.rateNone")}
        </p>
        <p className={common.hint}>{trans("proposals.brand.acceptanceNote")}</p>
      </CardContent>
    </Card>
  );
}

// C03 · one row of a creator's list: campaign and brand, direction, state, amount, last move
// and the button that opens the thread (or the invitation, when it is not answered yet).
function ProposalRow({
  proposal: p,
  directionLabel,
}: {
  proposal: ProposalSummary;
  directionLabel: string;
}) {
  const other = p.brand.name;
  const move = lastMove(p);
  const actor = move.actor === p.my_side ? trans("proposals.you") : other;
  const needsMe = p.waiting_on === "ME";
  const to = paths.dashboard.proposalDetail(p.id);
  return (
    <div className={mergeClassProp(styles.tr, needsMe && styles.trNeedsMe)} role="row">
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
        <StateBadge p={p} />
      </span>
      <Amount p={p} />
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

// E06 · one row of the brand's inbox; the whole row opens the thread (C04).
function BrandRow({
  proposal: p,
  directionLabel,
  showCampaign,
}: {
  proposal: ProposalSummary;
  directionLabel: string;
  /** Across all campaigns the row says which one; with one chosen it would only repeat. */
  showCampaign: boolean;
}) {
  const state = proposalState(p);
  const move = lastMove(p);
  const actor = move.actor === p.my_side ? trans("proposals.you") : p.creator.name;
  const label =
    state === "countered" && p.amount !== null
      ? trans("proposals.brand.countered", { amount: formatCurrency(p.amount, p.currency) })
      : state === "needsYou"
        ? trans("proposals.brand.needsReply")
        : undefined;
  return (
    <Link
      to={paths.dashboard.proposalDetail(p.id)}
      className={mergeClassProp(
        styles.tr,
        styles.trBrand,
        styles.trLink,
        p.waiting_on === "ME" && styles.trNeedsMe,
      )}
      role="row"
    >
      <span role="cell" className={styles.who}>
        <span className={styles.avatar} aria-hidden>
          {initials(p.creator.name)}
        </span>
        <span className={styles.whoText}>
          <span className={styles.title}>{p.creator.name}</span>
          {showCampaign ? (
            <span className={styles.campaignHint} title={p.campaign.title}>
              {p.campaign.title}
            </span>
          ) : null}
        </span>
      </span>
      <span role="cell">
        <Badge variant={p.box === "outgoing" ? "outline" : "secondary"}>
          {p.box === "outgoing" ? (
            <ArrowUpRight data-icon="inline-start" />
          ) : (
            <ArrowDownLeft data-icon="inline-start" />
          )}
          {directionLabel}
        </Badge>
      </span>
      <span role="cell">
        <StateBadge p={p} label={label} />
      </span>
      <Amount p={p} />
      <span role="cell" className={styles.right}>
        {p.match !== null ? <Badge className={styles.matchBadge}>{percent(p.match)}</Badge> : "—"}
      </span>
      <span
        role="cell"
        className={mergeClassProp(common.numeric, styles.right, styles.lastMove)}
        title={trans(`proposals.moves.${move.verb}` as never, { name: actor })}
      >
        {stamp(p.updated_at ?? p.created_at)}
      </span>
    </Link>
  );
}

export { ProposalsPage as Component };

import { BadgeCheck, BarChart3, Check, Download, Fingerprint, Flag, RefreshCw, Scale, Search, Send, TriangleAlert, UserX } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { InfoNotes } from "@/features/matching/InfoNotes";
import { useShortlist } from "@/features/matching/useShortlist";
import { Crumbs, FitBars, InitialsAvatar, MatchPill } from "@/features/matching/MatchParts";
import { bundleText, compactCount, ordinal, priceLabel, rankBadge, rupees, ruleName, shortDate, toneOf } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { Trans, trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import type { MatchPlatform, PriceBand, RecommendationRow } from "@/services/Matching/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { ShortlistPanel } from "./ShortlistPanel";

import styles from "./CampaignRecommendationsPage.module.scss";

const PAGE = 20;
const BANDS = ["WITHIN_BUDGET", "ABOVE_BUDGET", "PRICE_UNKNOWN"] as const;
const PLATFORMS: MatchPlatform[] = ["INSTAGRAM", "YOUTUBE", "BLUESKY"];
const ANY = "any";

/** "₹7,000 under your cap" / "₹2,000 over your cap" / "exactly your cap". */
function capLine(row: RecommendationRow): string {
  const { ask, budget } = row.price;
  if (ask == null) return trans("matching.discover.noPrice");
  if (budget == null) return trans("matching.discover.noCap");
  if (Math.abs(ask - budget) < 1) return trans("matching.discover.exactly");
  return ask < budget
    ? trans("matching.discover.under", { amount: rupees(budget - ask) })
    : trans("matching.discover.over", { amount: rupees(ask - budget) });
}

function evidenceLine(row: RecommendationRow): string {
  const c = row.creator;
  if (!c || c.followers == null) return trans("matching.discover.noNumbers");
  const followers = c.followers.toLocaleString("en-IN");
  return c.engagement_rate == null
    ? trans("matching.discover.evidenceNoEngagement", { followers, date: shortDate(c.as_of) })
    : trans("matching.discover.evidence", {
        followers,
        engagement: (c.engagement_rate * 100).toFixed(1),
        date: shortDate(c.as_of),
      });
}

const platformName = (p: string): string =>
  (PLATFORMS as string[]).includes(p) ? trans(`matching.discover.platformNames.${p as MatchPlatform}`) : p;

/** One E01 row (v9): tick, position, the creator with the evidence line, their bundle against the
 * cap, each side's fit, the match and why. Shared by Discover and the brand's search (A05b), which
 * adds why the creator matched the words as ``children`` and its own ``whyLabel`` (the row's
 * place in a search is not its Discover rank, which E02 shows). */
export function DiscoverRow({ campaignId, row, selected, onToggle, bundle, whyLabel, children }: {
  campaignId: string;
  row: RecommendationRow;
  selected: boolean;
  onToggle: (on: boolean) => void;
  bundle?: string | null;
  whyLabel?: string;
  children?: ReactNode;
}) {
  const flagged = row.review_reasons.length > 0;
  const badge = rankBadge(row);
  const position = badge.shown;
  const isSelected = selected;
  const where = [row.creator?.city, row.creator?.languages.join(", "), row.creator?.platforms.map((p) => platformName(p)).join(", ")]
    .filter(Boolean)
    .join(" · ");
  return (
    <article className={mergeClassProp(styles.row, isSelected && styles.rowSelected)}>
      <div className={styles.rowMain}>
        <Checkbox
          checked={isSelected}
          onCheckedChange={(on) => onToggle(on === true)}
          aria-label={trans("matching.recommendations.select", { name: row.creator_name ?? row.creator_id })}
        />
        <span
          className={styles.rank}
          title={badge.fullRank != null ? trans("matching.discover.fullRank", { rank: badge.fullRank }) : undefined}
        >
          {badge.shown ?? "—"}
        </span>
        <div className={styles.who}>
          <InitialsAvatar name={row.creator_name} tone={toneOf(row.creator_id)} />
          <div className={styles.whoText}>
            <p className={styles.name}>
              <Link to={paths.dashboard.campaignCreator(campaignId, row.creator_id)} className={styles.nameLink}>
                {row.creator_name ?? row.creator_id}
              </Link>
              {row.verified && (
                <Badge variant="outline" className={common.badgeSuccess}>
                  <BadgeCheck aria-hidden />
                  {trans("matching.discover.verified")}
                </Badge>
              )}
              {flagged && (
                <Badge variant="outline" className={common.badgeWarning}>
                  <Flag aria-hidden />
                  {trans(row.review_reasons.length === 1 ? "matching.discover.flags" : "matching.discover.flagsMany", {
                    count: row.review_reasons.length,
                  })}
                </Badge>
              )}
            </p>
            {where && <p className={common.hint}>{where}</p>}
          </div>
        </div>
        <div className={styles.bundle}>
          <p className={styles.ask}>{row.price.ask != null ? `₹${rupees(row.price.ask)}` : priceLabel(row.price)}</p>
          {bundle && <p className={common.hint}>{bundle}</p>}
          <p className={common.hint}>{capLine(row)}</p>
        </div>
        <FitBars
          mine={row.brand_side_score}
          theirs={row.creator_side_score}
          mineLabel={trans("matching.discover.forYou")}
          theirsLabel={trans("matching.discover.forThem")}
        />
        <div className={styles.right}>
          <MatchPill value={row.reciprocal_score} />
        </div>
      </div>
      <p className={styles.evidence}>{evidenceLine(row)}</p>
      {/* Why they fit (v9 E01): the plain reason and the way to E02. A flagged row says
          both in its flag box below instead. */}
      {!flagged && (
        <p className={styles.why}>
          <span>{row.reason}</span>
          <Link to={paths.dashboard.match(campaignId, row.creator_id)} className={styles.accentLink}>
            {whyLabel ?? trans("matching.discover.whyRanked", { rank: ordinal(position) })} →
          </Link>
        </p>
      )}
      {flagged && (
        <div className={styles.flagBox}>
          <Flag aria-hidden className={common.iconSmall} />
          <ul className={styles.flagList}>
            {row.review_reasons.map((flag) => (
              <li key={`${flag.rule}-${flag.detail}`}>
                <strong>{ruleName(flag.rule)}</strong>: {flag.detail}
              </li>
            ))}
          </ul>
          <Link to={paths.dashboard.match(campaignId, row.creator_id)} className={styles.accentLink}>
            {whyLabel ?? trans("matching.discover.whyRanked", { rank: ordinal(position) })} →
          </Link>
        </div>
      )}
      {!flagged && row.gate.badge && (
        <div className={styles.infoBox}>
          <Scale aria-hidden className={common.iconSmall} />
          <span>{row.gate.badge}</span>
        </div>
      )}
      <InfoNotes notes={row.info} />
    {children}
    </article>
  );
}

/** E01 Discover · Ranked list (v9): the stored ranking with its evidence, each side's fit and the
 * shortlist (E05). Every number comes from the API; nothing is re-scored here. */
export function CampaignRecommendationsPage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const band = (params.get("price") as PriceBand | null) ?? null;
  const platform = (params.get("platform") as MatchPlatform | null) ?? null;
  const hideFlagged = params.get("flagged") === "hide";
  const offset = Math.max(0, Number(params.get("offset") ?? 0) || 0);
  const [query, setQuery] = useState("");
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  // The shortlist (ids, kept for E02 / E04 / E05) and the rows seen on this list (for the card).
  const shortlist = useShortlist(id);
  const [selected, setSelected] = useState<Record<string, RecommendationRow>>({});

  const page = useApi(matchingService.recommendations);
  const status = hideFlagged ? "eligible" : "all";
  const { execute } = page;
  const load = () => void execute(id, { status, price_band: band, platform, limit: PAGE, offset });
  const generate = useApi(matchingService.generate, { onSuccess: load });
  useEffect(() => {
    void execute(id, { status, price_band: band, platform, limit: PAGE, offset });
  }, [execute, id, status, band, platform, offset]);

  // Out-of-date results are recalculated when the page is opened: once per campaign per visit, so
  // a failed or still-stale run never loops. The Refresh button stays for trying again.
  const autoRefreshed = useRef<string>();
  const outOfDate = page.data?.campaign_id === id && page.data.staleness.stale;
  const { execute: recalculate } = generate;
  useEffect(() => {
    if (!outOfDate || autoRefreshed.current === id) return;
    autoRefreshed.current = id;
    void recalculate(id);
  }, [outOfDate, id, recalculate]);

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value && value !== ANY) next.set(key, value);
    else next.delete(key);
    if (key !== "offset") next.delete("offset");
    setParams(next);
  };

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (page.data?.items ?? []).filter(
      (row) =>
        (!verifiedOnly || row.verified) &&
        (!needle ||
          (row.creator_name ?? "").toLowerCase().includes(needle) ||
          (row.creator?.city ?? "").toLowerCase().includes(needle)),
    );
  }, [page.data, query, verifiedOnly]);

  useEffect(() => {
    const items = page.data?.items ?? [];
    setSelected((current) => {
      const next = { ...current };
      for (const row of items) if (shortlist.ids.includes(row.creator_id)) next[row.creator_id] = row;
      return next;
    });
  }, [page.data, shortlist.ids]);

  if (page.error) return <ErrorScreen error={page.error} onRetry={load} />;
  if (!page.data) return <PageLoader />;
  const data = page.data;
  const campaign = data.campaign;
  const notGenerated = data.staleness.reasons.includes("not_generated");
  const reach = data.totals.eligible + data.totals.review + data.totals.excluded;
  // A run that found nobody eligible stores nothing to list: say so, with the way to the reasons,
  // instead of a title that counts people who aren't on the page.
  const noneEligible = !notGenerated && data.totals.eligible === 0 && data.items.length === 0;
  const ranked = noneEligible ? 0 : data.totals.eligible + data.totals.review;
  // Only the top eligible creators are stored: no flagged rows to hide, so no filter for them.
  const flaggedListed = !data.listed || data.listed.review > 0;
  const bundle = bundleText(campaign?.deliverables);
  const shortlisted = Object.values(selected).filter((row) => shortlist.has(row.creator_id));
  const pageAsks = data.items.reduce((sum, row) => sum + (row.price.ask ?? 0), 0);
  const toggle = (row: RecommendationRow, on: boolean) => {
    shortlist.set(row.creator_id, on);
    setSelected((current) => {
      const next = { ...current };
      if (on) next[row.creator_id] = row;
      else delete next[row.creator_id];
      return next;
    });
  };

  return (
    <div className={styles.root}>
      <Crumbs
        items={[
          { label: trans("matching.discover.crumbCampaigns"), to: paths.dashboard.campaigns },
          { label: campaign?.title ?? "—", to: paths.dashboard.campaignDetail(id) },
          { label: trans("matching.discover.crumbDiscover") },
        ]}
      />
      <header className={styles.header}>
        <div className={common.stackTight}>
          <h1 className={common.pageTitle}>{trans("matching.discover.title", { count: ranked })}</h1>
          <p className={common.pageDescription}>
            <Trans
              k="matching.discover.subtitle"
              values={{
                reach,
                excluded: data.totals.excluded,
                date: shortDate(data.staleness.computed_at),
                link: (text) => (
                  <Link className={styles.accentLink} to={paths.dashboard.campaignExclusions(id)}>
                    {text}
                  </Link>
                ),
              }}
            />
          </p>
        </div>
        <div className={styles.headerActions}>
          <Button variant="outline" disabled title={trans("matching.discover.inviteLater")}>
            <Download aria-hidden />
            {trans("matching.discover.export")}
          </Button>
          {shortlist.ids.length > 0 ? (
            <Link to={paths.dashboard.campaignInvite(id, shortlist.ids)} className={buttonVariants()}>
              <Send aria-hidden />
              {trans("matching.discover.invite", { count: shortlist.ids.length })}
            </Link>
          ) : (
            <Button disabled>
              <Send aria-hidden />
              {trans("matching.discover.invite", { count: 0 })}
            </Button>
          )}
        </div>
      </header>

      {(data.staleness.stale || generate.isLoading) && (
        <Alert className={styles.stale}>
          <TriangleAlert aria-hidden />
          <AlertDescription className={styles.staleRow}>
            <span>
              {generate.isLoading
                ? trans("matching.generating")
                : trans(notGenerated ? "matching.notGenerated" : "matching.stale")}
            </span>
            <Button size="sm" variant="outline" disabled={generate.isLoading} onClick={() => void generate.execute(id)}>
              {generate.isLoading ? <Spinner aria-hidden /> : <RefreshCw aria-hidden />}
              {trans("matching.refresh")}
            </Button>
          </AlertDescription>
        </Alert>
      )}
      {generate.error && <ErrorScreen error={generate.error} />}

      <Card className={styles.toolbar}>
        <CardContent className={styles.toolbarRow}>
          <label className={styles.search}>
            <Search aria-hidden className={common.iconSmall} />
            <Input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={trans("matching.discover.searchPlaceholder")}
              aria-label={trans("matching.discover.searchPlaceholder")}
              className={styles.searchInput}
            />
          </label>
          <Select value={band ?? ANY} onValueChange={(value) => setParam("price", value)}>
            <SelectTrigger className={styles.select} aria-label={trans("matching.recommendations.priceLabel")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ANY}>{trans("matching.recommendations.priceAll")}</SelectItem>
              {BANDS.map((value) => (
                <SelectItem key={value} value={value}>
                  {trans(`matching.discover.bands.${value}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <span className={styles.divider} aria-hidden />
          <div className={styles.chips} role="group" aria-label={trans("matching.recommendations.platformLabel")}>
            {PLATFORMS.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={platform === value}
                className={mergeClassProp(styles.chip, platform === value && styles.chipOn)}
                onClick={() => setParam("platform", platform === value ? null : value)}
              >
                {platform === value && <Check aria-hidden className={common.iconSmall} />}
                {trans(`matching.discover.platformNames.${value}`)}
              </button>
            ))}
            <button
              type="button"
              aria-pressed={verifiedOnly}
              className={mergeClassProp(styles.chip, verifiedOnly && styles.chipOn)}
              onClick={() => setVerifiedOnly((on) => !on)}
            >
              {trans("matching.discover.verifiedOnly")}
            </button>
            {(flaggedListed || hideFlagged) && (
              <button
                type="button"
                aria-pressed={hideFlagged}
                className={mergeClassProp(styles.chip, hideFlagged && styles.chipOn)}
                onClick={() => setParam("flagged", hideFlagged ? null : "hide")}
              >
                {trans("matching.discover.hideFlagged")}
              </button>
            )}
          </div>
          <label className={styles.fairness} title={trans("matching.discover.fairnessHint")}>
            <span>{trans("matching.discover.fairness")}</span>
            <Switch disabled aria-label={trans("matching.discover.fairness")} />
          </label>
        </CardContent>
      </Card>

      <div className={styles.layout}>
        <Card className={styles.list}>
          <div className={styles.listHead} aria-hidden>
            <span />
            <span>#</span>
            <span>{trans("matching.discover.columns.creator")}</span>
            <span>{trans("matching.discover.columns.bundle")}</span>
            <span>{trans("matching.discover.columns.fit")}</span>
            <span className={styles.right}>{trans("matching.discover.columns.match")}</span>
          </div>
          {visible.length === 0 && noneEligible && (
            <p className={styles.empty}>
              <Trans
                k="matching.discover.noneEligible"
                values={{
                  review: data.totals.review,
                  excluded: data.totals.excluded,
                  link: (text) => (
                    <Link className={styles.accentLink} to={paths.dashboard.campaignExclusions(id)}>
                      {text}
                    </Link>
                  ),
                }}
              />
            </p>
          )}
          {visible.length === 0 && !noneEligible && <p className={styles.empty}>{trans("matching.discover.noResults")}</p>}
          {visible.map((row) => (
            <DiscoverRow
              key={row.creator_id}
              campaignId={id}
              row={row}
              selected={shortlist.has(row.creator_id)}
              onToggle={(on) => toggle(row, on)}
              bundle={bundle}
            />
          ))}
          <footer className={styles.pager}>
            <span className={common.hint}>
              {trans("matching.discover.showing", {
                shown: Math.min(offset + data.items.length, data.total),
                total: data.total,
                selected: shortlisted.length,
              })}
            </span>
            <span className={common.row}>
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setParam("offset", String(Math.max(0, offset - PAGE)))}>
                {trans("matching.discover.previous")}
              </Button>
              <Button variant="outline" size="sm" disabled={offset + PAGE >= data.total} onClick={() => setParam("offset", String(offset + PAGE))}>
                {trans("matching.discover.next")}
              </Button>
            </span>
          </footer>
        </Card>

        <aside className={styles.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <BarChart3 aria-hidden className={common.iconMuted} />
                {trans("matching.discover.numbersTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={styles.facts}>
              <dl className={styles.factList}>
                <div className={styles.fact}>
                  <dt>{trans("matching.discover.inReach")}</dt>
                  <dd>{trans("matching.discover.inReachValue", { count: reach })}</dd>
                </div>
                <div className={styles.fact}>
                  <dt>{trans("matching.discover.passed")}</dt>
                  <dd>{trans("matching.discover.passedValue", { count: ranked })}</dd>
                </div>
                <div className={styles.fact}>
                  <dt>{trans("matching.discover.budgetLabel")}</dt>
                  <dd>
                    {campaign?.budget_max != null
                      ? trans("matching.discover.budgetValue", {
                          count: data.items.length,
                          sum: compactCount(pageAsks),
                          budget: rupees(campaign.budget_max),
                        })
                      : trans("matching.discover.budgetNone")}
                  </dd>
                </div>
              </dl>
              <Link to={paths.dashboard.campaignExclusions(id)} className={buttonVariants({ variant: "outline", size: "sm" })}>
                <UserX aria-hidden />
                {trans("matching.discover.seeLeftOut", { count: data.totals.excluded })}
              </Link>
            </CardContent>
          </Card>

          <ShortlistPanel campaignId={id} rows={shortlisted} invite={shortlist.ids} />

          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Fingerprint aria-hidden className={common.iconMuted} />
                {trans("matching.discover.savedTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <p className={styles.savedBody}>
                {trans("matching.discover.savedBody", { date: shortDate(data.staleness.computed_at) })}
              </p>
              <p className={common.hint}>{trans("matching.discover.savedHint")}</p>
              {data.run_id && <p className={common.hint}>{trans("matching.discover.run", { run: data.run_id.slice(0, 8) })}</p>}
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

export { CampaignRecommendationsPage as Component };

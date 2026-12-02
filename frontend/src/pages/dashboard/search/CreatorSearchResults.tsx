import { ArrowRight, BookOpenText, Filter, ListOrdered, Plus, Sparkles } from "lucide-react";
import { type ReactNode, useEffect } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Crumbs, InitialsAvatar } from "@/features/matching/MatchParts";
import { ruleName, toneOf } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { Trans, trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import type { BrandSearchHit, CampaignSearchCard, MatchPlatform, SearchSort } from "@/services/Matching/types";
import { wallService } from "@/services/Wall/wallService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { OpportunityCard } from "./OpportunitiesSections";
import opp from "./OpportunitiesSections.module.scss";
import styles from "./CreatorSearchResults.module.scss";

const PLATFORMS: MatchPlatform[] = ["INSTAGRAM", "YOUTUBE", "BLUESKY"];
const ANY = "any";
const PAGE = 20;

const lowerFirst = (text: string) => (text ? text[0].toLowerCase() + text.slice(1) : text);

/** "⌕ Matches 'millet snacks' · you already have a deal here" / "Close in meaning … · <reason>". */
function searchLine(card: CampaignSearchCard, q: string): string {
  const how = card.search.exact_name
    ? trans("universalSearch.exactName")
    : card.search.matched_by === "meaning"
      ? trans("universalSearch.matchedMeaning", { q })
      : card.search.matched_by === "brand"
        ? trans("universalSearch.matchedBrand", { brand: card.brand_name ?? "—" })
        : trans("universalSearch.matchedLine", { q });
  const second = card.in_collaboration
    ? trans("universalSearch.dealHere")
    : card.review_reasons.length === 0
      ? lowerFirst(card.reason)
      : "";
  return [how, second].filter(Boolean).join(" · ");
}

/** A05 (topic) and A05c (brand name) · Search results for a creator (v10): Opportunities narrowed
 * by her words. Search decides which campaigns and brands are listed; her limits and the two-way
 * match decide the order, with the same cards and scores as B11. */
export function CreatorSearchResults() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q")?.trim() ?? "";
  const sort = (params.get("sort") === "relevance" ? "relevance" : "match") as SearchSort;
  const platform = (params.get("platform") as MatchPlatform | null) ?? null;
  const tab = params.get("tab") === "brands" ? "brands" : "campaigns";
  const offset = Math.max(0, Number(params.get("offset") ?? 0) || 0);
  const page = useApi(matchingService.searchCampaigns);
  const { execute } = page;
  const load = () => void execute({ q, sort, platform, limit: PAGE, offset });

  useEffect(() => {
    if (q.length >= 2) void execute({ q, sort, platform, limit: PAGE, offset });
  }, [execute, q, sort, platform, offset]);

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value && value !== ANY) next.set(key, value);
    else next.delete(key);
    if (key !== "offset") next.delete("offset");
    setParams(next);
  };

  if (q.length < 2) return <p className={common.mutedText}>{trans("universalSearch.start")}</p>;
  if (page.error) return <ErrorScreen error={page.error} onRetry={load} />;
  if (!page.data) return <PageLoader />;
  const data = page.data;
  const named = data.brands[0]?.name_match === "exact" ? data.brands[0] : null;
  const crumbs = <Crumbs items={[{ label: trans("universalSearch.crumb") }, { label: `“${q}”` }]} />;

  if (named) return <BrandNameResults q={q} brand={named} data={data} crumbs={crumbs} />;

  const notOpen = Object.entries(data.not_open_by_rule).sort((a, b) => b[1] - a[1]);
  return (
    <div className={opp.root}>
      {crumbs}
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>
          {data.total === 1
            ? trans("universalSearch.creatorTitleOne", { q })
            : trans("universalSearch.creatorTitle", { count: data.total, q })}
        </h1>
        <p className={common.pageDescription}>
          {data.not_open > 0 ? (
            <Trans
              k="universalSearch.creatorSubtitle"
              values={{ missed: data.not_open, link: (text) => <a href="#missed" className={opp.accentLink}>{text}</a> }}
            />
          ) : (
            trans("universalSearch.creatorSubtitleAll")
          )}
        </p>
      </header>

      <div className={opp.controls}>
        <div className={opp.tabs} role="tablist">
          <button type="button" role="tab" aria-selected={tab === "campaigns"} className={mergeClassProp(opp.tab, tab === "campaigns" && opp.tabOn)} onClick={() => setParam("tab", null)}>
            {trans("universalSearch.tabCampaigns")} <span className={opp.tabCount}>{data.total}</span>
          </button>
          <button type="button" role="tab" aria-selected={tab === "brands"} className={mergeClassProp(opp.tab, tab === "brands" && opp.tabOn)} onClick={() => setParam("tab", "brands")}>
            {trans("universalSearch.tabBrands")} <span className={opp.tabCount}>{data.brands.length}</span>
          </button>
        </div>
        <Select value={platform ?? ANY} onValueChange={(value) => setParam("platform", value)}>
          <SelectTrigger className={opp.select} aria-label={trans("matching.recommendations.platformLabel")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ANY}>{trans("universalSearch.platformAny")}</SelectItem>
            {PLATFORMS.map((value) => (
              <SelectItem key={value} value={value}>
                {trans(`matching.discover.platformNames.${value}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={sort} onValueChange={(value) => setParam("sort", value === "match" ? null : value)}>
          <SelectTrigger className={mergeClassProp(opp.select, styles.sortSelect)} aria-label={trans("matching.opps.sort")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="match">{trans("universalSearch.sortMatch")}</SelectItem>
            <SelectItem value="relevance">{trans("universalSearch.sortRelevance")}</SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div className={opp.layout}>
        <div className={opp.main}>
          {tab === "brands" ? (
            <>
              {data.brands.length === 0 && <p className={common.mutedText}>{trans("universalSearch.noBrands", { q })}</p>}
              {data.brands.map((brand) => (
                <BrandChip key={brand.id} brand={brand} wide />
              ))}
            </>
          ) : (
            <>
              {data.brands.length > 0 && (
                <section aria-label={trans("universalSearch.brandsFor", { q })}>
                  <p className={styles.stripLabel}>{trans("universalSearch.brandsFor", { q })}</p>
                  <div className={styles.strip}>
                    {data.brands.slice(0, 3).map((brand) => (
                      <BrandChip key={brand.id} brand={brand} />
                    ))}
                  </div>
                </section>
              )}
              {data.campaigns.length === 0 && <p className={common.mutedText}>{trans("universalSearch.noneOpen", { q })}</p>}
              {data.campaigns.map((card) => (
                <CampaignResult key={card.campaign_id} card={card} q={q} />
              ))}
              {data.total > PAGE && (
                <div className={common.row}>
                  <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setParam("offset", String(Math.max(0, offset - PAGE)))}>
                    {trans("matching.discover.previous")}
                  </Button>
                  <Button variant="outline" size="sm" disabled={offset + PAGE >= data.total} onClick={() => setParam("offset", String(offset + PAGE))}>
                    {trans("matching.discover.next")}
                  </Button>
                </div>
              )}
            </>
          )}
        </div>

        <aside className={opp.side}>
          <Card id="missed">
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Filter aria-hidden className={common.iconMuted} />
                {trans("universalSearch.whyNotTitle", { count: data.not_open })}
              </CardTitle>
              <p className={common.hint}>{trans("universalSearch.whyNotHint")}</p>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <ul className={opp.missed}>
                {notOpen.map(([rule, count]) => (
                  <li key={rule}>
                    <span>{ruleName(rule)}</span>
                    <span className={opp.missedCount}>{count}</span>
                  </li>
                ))}
                <li className={opp.missedTotal}>
                  <span>{trans("matching.opps.total")}</span>
                  <span className={opp.missedCount}>{data.not_open}</span>
                </li>
              </ul>
              <Link to={paths.dashboard.creatorSetup.ratesAvailability} className={buttonVariants({ variant: "outline", size: "sm" })}>
                {trans("universalSearch.reviewFloor")}
              </Link>
            </CardContent>
          </Card>
          <BuiltCard prefix="creator" />
          <Card className={styles.note}>
            <CardContent>
              <p className={common.hint}>
                <Trans k="universalSearch.exactCampaignNote" values={{ strong: (text) => <strong>{text}</strong> }} />
              </p>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

function CampaignResult({ card, q }: { card: CampaignSearchCard; q: string }) {
  return (
    <OpportunityCard
      row={card}
      searchLine={searchLine(card, q)}
      badge={
        card.in_collaboration ? (
          <Badge variant="outline" className={common.badgeSuccess}>{trans("universalSearch.inCollaboration")}</Badge>
        ) : card.search.exact_name ? (
          <Badge variant="secondary">{trans("universalSearch.exactName")}</Badge>
        ) : undefined
      }
    />
  );
}

/** A brand in the strip ("Aurum Foods · Millet snacks · 2 open") or the Brands tab. */
function BrandChip({ brand, wide = false }: { brand: BrandSearchHit; wide?: boolean }) {
  const open = brand.open_campaigns === 1
    ? trans("universalSearch.openCampaign")
    : trans("universalSearch.openCampaigns", { count: brand.open_campaigns });
  return (
    <Link to={paths.dashboard.brandPublic(brand.id)} className={mergeClassProp(styles.brandChip, wide && styles.brandChipWide)}>
      <InitialsAvatar name={brand.brand_name} tone={toneOf(brand.id)} square />
      <span className={styles.brandText}>
        <span className={styles.brandName}>{brand.brand_name}</span>
        <span className={common.hint}>{[brand.industry, wide ? brand.city : null, open].filter(Boolean).join(" · ")}</span>
      </span>
      {wide && brand.name_match && (
        <Badge variant="secondary">{trans("universalSearch.exactName")}</Badge>
      )}
    </Link>
  );
}

/** "How this list is built", 4 steps (creator: A05; brand: A05b). */
export function BuiltCard({ prefix }: { prefix: "creator" | "brand" }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <ListOrdered aria-hidden className={common.iconMuted} />
          {trans("universalSearch.builtTitle")}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <ol className={opp.steps}>
          {([1, 2, 3, 4] as const).map((n) => (
            <li key={n} className={opp.step}>
              <span className={opp.stepNumber}>{n}</span>
              <span>
                <span className={opp.stepTitle}>{trans(`universalSearch.${prefix}Step${n}`)}</span>{" "}
                <span className={common.hint}>{trans(`universalSearch.${prefix}Step${n}Text`)}</span>
              </span>
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  );
}

/** A05c: the words are a brand's name, so the brand card comes first, then its open campaigns
 * (best for her first), then similar brands. */
function BrandNameResults({ q, brand, data, crumbs }: {
  q: string;
  brand: BrandSearchHit;
  data: { campaigns: CampaignSearchCard[]; brands: BrandSearchHit[] };
  crumbs: ReactNode;
}) {
  const follow = useApi(wallService.follow);
  const theirs = data.campaigns.filter((card) => card.brand_id === brand.id);
  const similar = data.brands.filter((b) => b.id !== brand.id).slice(0, 3);
  const linked = brand.collaborations_in_progress > 0;
  const following = follow.data?.following ?? false;
  const open = brand.open_campaigns === 1
    ? trans("universalSearch.openCampaign")
    : trans("universalSearch.openCampaigns", { count: brand.open_campaigns });
  return (
    <div className={opp.root}>
      {crumbs}
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>{trans("universalSearch.brandTitle", { q })}</h1>
        <p className={common.pageDescription}>{trans("universalSearch.brandSubtitle")}</p>
      </header>

      <div className={opp.layout}>
        <div className={opp.main}>
          <Card>
            <CardContent className={styles.brandCard}>
              <div className={styles.brandTop}>
                <InitialsAvatar name={brand.brand_name} tone={toneOf(brand.id)} square />
                <div className={styles.brandText}>
                  <p className={styles.brandHeadline}>
                    {brand.brand_name}
                    <Badge className={styles.exactBadge}>{trans("universalSearch.exactName")}</Badge>
                  </p>
                  <p className={common.hint}>{[brand.industry, brand.city, open].filter(Boolean).join(" · ")}</p>
                </div>
                <div className={styles.brandActions}>
                  <Button variant="outline" size="sm" disabled={follow.isLoading} onClick={() => void follow.execute(brand.id, "BRAND", !following)}>
                    {!following && <Plus aria-hidden />}
                    {following ? trans("universalSearch.following") : trans("universalSearch.follow")}
                  </Button>
                  <Link to={paths.dashboard.brandPublic(brand.id)} className={buttonVariants({ size: "sm" })}>
                    {trans("universalSearch.brandPage")}
                    <ArrowRight aria-hidden />
                  </Link>
                </div>
              </div>
              {linked && (
                <Link to={paths.dashboard.knowledgeForBrand(brand.id)} className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.rulesLink)}>
                  <BookOpenText aria-hidden />
                  {trans("universalSearch.askRules")}
                </Link>
              )}
            </CardContent>
          </Card>

          <p className={styles.stripLabel}>{trans("universalSearch.brandCampaignsFor", { brand: brand.brand_name })}</p>
          {theirs.length === 0 && <p className={common.mutedText}>{trans("universalSearch.noneOpen", { q })}</p>}
          {theirs.map((card) => (
            <CampaignResult key={card.campaign_id} card={card} q={q} />
          ))}

          {similar.length > 0 && (
            <section aria-label={trans("universalSearch.similarBrands")}>
              <p className={styles.stripLabel}>{trans("universalSearch.similarBrands")}</p>
              <div className={styles.strip}>
                {similar.map((b) => (
                  <BrandChip key={b.id} brand={b} />
                ))}
              </div>
            </section>
          )}
        </div>

        <aside className={opp.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Sparkles aria-hidden className={common.iconMuted} />
                {trans("universalSearch.whatMatchedTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={styles.matchedList}>
              <p><Trans k="universalSearch.whatMatchedBrand" values={{ q, brand: brand.brand_name, strong: (t) => <strong>{t}</strong> }} /></p>
              <p><Trans k="universalSearch.whatMatchedCampaigns" values={{ strong: (t) => <strong>{t}</strong> }} /></p>
              <p><Trans k="universalSearch.whatMatchedSimilar" values={{ strong: (t) => <strong>{t}</strong> }} /></p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>{trans("universalSearch.youAndTitle", { brand: brand.brand_name })}</CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <p className={styles.youAnd}>
                {linked
                  ? trans("universalSearch.youAndBody", { count: brand.collaborations_in_progress, campaign: brand.collaboration_campaign ?? "—" })
                  : trans("universalSearch.youAndNone", { brand: brand.brand_name })}
              </p>
              {linked && brand.collaboration_id && (
                <Link to={paths.dashboard.collaborationDetail(brand.collaboration_id)} className={buttonVariants({ variant: "outline", size: "sm" })}>
                  {trans("universalSearch.openCollaboration")}
                </Link>
              )}
            </CardContent>
          </Card>
          <Card className={styles.note}>
            <CardContent>
              <p className={common.hint}>
                <Trans k="universalSearch.notDiscoverable" values={{ strong: (t) => <strong>{t}</strong> }} />
              </p>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

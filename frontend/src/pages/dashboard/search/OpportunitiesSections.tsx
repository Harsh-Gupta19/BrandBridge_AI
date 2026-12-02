import { ArrowRight, Bookmark, Filter, ListOrdered, RefreshCw, Search, Sparkles, TriangleAlert } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { InfoNotes } from "@/features/matching/InfoNotes";
import { FitBars, InitialsAvatar, MatchPill } from "@/features/matching/MatchParts";
import { bundleText, dateWindow, rupees, ruleName, toneOf } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { Trans, trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import type { MatchPlatform, OpportunitySection } from "@/services/Matching/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./OpportunitiesSections.module.scss";

const PLATFORMS: MatchPlatform[] = ["INSTAGRAM", "YOUTUBE", "BLUESKY"];
const ANY = "any";
const LANGUAGE_NAMES: Record<string, string> = {
  en: "English", hi: "Hindi", mr: "Marathi", ta: "Tamil", te: "Telugu", bn: "Bengali", kn: "Kannada",
};

const platformsOf = (row: OpportunitySection): string[] =>
  [...new Set((row.deliverables ?? []).map((d) => d.content_type.split("_")[0]))];

/** B11 Creator opportunities (v9), from the creator's stored matches: cards with the terms, each
 * side's fit and a plain reason; the campaigns that didn't reach the creator, counted by rule. */
export function OpportunitiesSections() {
  const feed = useApi(matchingService.opportunities);
  const refresh = useApi(matchingService.refreshOpportunities, { onSuccess: () => void feed.execute(0) });
  const [platform, setPlatform] = useState<string>(ANY);
  const { execute } = feed;
  useEffect(() => {
    void execute(0);
  }, [execute]);

  if (feed.error) return <ErrorScreen error={feed.error} onRetry={() => void execute(0)} />;
  if (!feed.data) return <PageLoader />;
  const data = feed.data;
  const staleness = data.staleness;
  const notGenerated = staleness?.reasons.includes("not_generated") ?? false;
  const notShown = Object.entries(data.not_shown).sort((a, b) => b[1] - a[1]);
  const missed = data.excluded?.length ?? notShown.reduce((sum, [, n]) => sum + n, 0);
  const eligible = data.recommended.length + data.worth_a_look.length;
  const keep = (row: OpportunitySection) => platform === ANY || platformsOf(row).includes(platform);

  return (
    <div className={styles.root}>
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>{trans("opportunities.title")}</h1>
        <p className={common.pageDescription}>
          <Trans
            k="matching.opps.subtitle"
            values={{
              eligible,
              open: data.candidates_evaluated ?? eligible + missed,
              missed,
              link: (text) => (
                <a href="#missed" className={styles.accentLink}>
                  {text}
                </a>
              ),
            }}
          />
        </p>
      </header>

      {(staleness?.stale || refresh.isLoading) && (
        <Alert>
          <TriangleAlert aria-hidden />
          <AlertDescription className={styles.staleRow}>
            <span>{trans(notGenerated ? "matching.opportunities.notGenerated" : "matching.opportunities.stale")}</span>
            <Button size="sm" disabled={refresh.isLoading} onClick={() => void refresh.execute()}>
              {refresh.isLoading ? <Spinner aria-hidden /> : <RefreshCw aria-hidden />}
              {trans(notGenerated ? "matching.opportunities.find" : "matching.refresh")}
            </Button>
          </AlertDescription>
        </Alert>
      )}
      {refresh.error && <ErrorScreen error={refresh.error} />}

      <div className={styles.controls}>
        <div className={styles.tabs} role="tablist">
          <button type="button" role="tab" aria-selected className={mergeClassProp(styles.tab, styles.tabOn)}>
            {trans("matching.opps.tabAll")} <span className={styles.tabCount}>{eligible}</span>
          </button>
          {(["tabInvited", "tabSaved"] as const).map((tab) => (
            <button key={tab} type="button" role="tab" aria-selected={false} disabled title={trans("matching.opps.laterHint")} className={styles.tab}>
              {trans(`matching.opps.${tab}`)} <span className={styles.tabCount}>0</span>
            </button>
          ))}
        </div>
        <Select value={platform} onValueChange={setPlatform}>
          <SelectTrigger className={styles.select} aria-label={trans("matching.recommendations.platformLabel")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ANY}>{trans("matching.opps.platformAny")}</SelectItem>
            {PLATFORMS.map((value) => (
              <SelectItem key={value} value={value}>
                {trans(`matching.discover.platformNames.${value}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span className={styles.sort}>
          {trans("matching.opps.sort")}
          <Badge variant="outline">{trans("matching.opps.sortBest")}</Badge>
        </span>
      </div>

      <div className={styles.layout}>
        <div className={styles.main}>
          {data.recommended.filter(keep).length === 0 && <p className={common.mutedText}>{trans("matching.opps.empty")}</p>}
          {data.recommended.filter(keep).map((row) => (
            <OpportunityCard key={row.campaign_id} row={row} />
          ))}
          {data.worth_a_look.filter(keep).length > 0 && (
            <section className={styles.worth} aria-label={trans("matching.opps.worthTitle")}>
              <h2 className={common.sectionHeading}>{trans("matching.opps.worthTitle")}</h2>
              <p className={common.hint}>{trans("matching.opps.worthHint")}</p>
              {data.worth_a_look.filter(keep).map((row) => (
                <OpportunityCard key={row.campaign_id} row={row} />
              ))}
            </section>
          )}
        </div>

        <aside className={styles.side}>
          <Card id="missed">
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Filter aria-hidden className={common.iconMuted} />
                {trans("matching.opps.missedTitle", { count: missed })}
              </CardTitle>
              <CardDescription>{trans("matching.opps.missedHint")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <ul className={styles.missed}>
                {notShown.map(([rule, count]) => (
                  <li key={rule}>
                    <span>{ruleName(rule)}</span>
                    <span className={styles.missedCount}>{count}</span>
                  </li>
                ))}
                <li className={styles.missedTotal}>
                  <span>{trans("matching.opps.total")}</span>
                  <span className={styles.missedCount}>{missed}</span>
                </li>
              </ul>
              <Link to={paths.dashboard.creatorSetup.ratesAvailability} className={buttonVariants({ variant: "outline", size: "sm" })}>
                {trans("matching.opps.reviewRates")}
              </Link>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <ListOrdered aria-hidden className={common.iconMuted} />
                {trans("matching.opps.builtTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <ol className={styles.steps}>
                {([1, 2, 3, 4] as const).map((n) => (
                  <li key={n} className={styles.step}>
                    <span className={styles.stepNumber}>{n}</span>
                    <span>
                      <span className={styles.stepTitle}>{trans(`matching.opps.step${n}`)}</span>
                      <span className={common.hint}>{trans(`matching.opps.step${n}Text`)}</span>
                    </span>
                  </li>
                ))}
              </ol>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

/** One B11 card. Search results (A05 / A05c) reuse it: ``searchLine`` says why the campaign
 * matched the words (in place of the plain reason) and ``badge`` sits by the title. */
export function OpportunityCard({ row, searchLine, badge }: {
  row: OpportunitySection;
  searchLine?: ReactNode;
  badge?: ReactNode;
}) {
  const bundle = bundleText(row.deliverables);
  const ask = row.price.ask;
  const cap = row.budget_per_creator ?? null;
  return (
    <Card>
      <CardContent className={styles.card}>
        <div className={styles.cardTop}>
          <InitialsAvatar name={row.brand_name ?? row.title} tone={toneOf(row.brand_id ?? row.campaign_id)} square />
          <div className={styles.cardText}>
            <h3 className={styles.title}>
              <Link to={paths.dashboard.match(row.campaign_id, row.creator_id)} className={styles.titleLink}>
                {row.title}
              </Link>
              {badge}
            </h3>
            <p className={common.hint}>
              {[row.brand_name, dateWindow(row.starts_on, row.ends_on)].filter(Boolean).join(" · ")}
            </p>
            {row.brief_excerpt && <p className={styles.brief}>{row.brief_excerpt}</p>}
            <div className={styles.chips}>
              {bundle && ask != null && (
                <Badge variant="outline">{trans("matching.opps.yourBundle", { bundle, amount: rupees(ask) })}</Badge>
              )}
              {cap != null && <Badge variant="outline">{trans("matching.opps.theirCap", { amount: rupees(cap) })}</Badge>}
              {cap != null && ask != null && cap > ask && (
                <Badge variant="outline" className={common.badgeSuccess}>
                  {trans("matching.opps.headroom", { amount: rupees(cap - ask) })}
                </Badge>
              )}
              {/* Her price (her card for the brief, read from today's rates) above their cap. */}
              {cap != null && ask != null && ask > cap && (
                <Badge variant="outline" className={common.badgeWarning}>
                  {trans("matching.opps.overCap", { amount: rupees(ask) })}
                </Badge>
              )}
              {(row.languages ?? []).slice(0, 2).map((code) => (
                <Badge key={code} variant="outline" className={common.badgeSuccess}>
                  {trans("matching.opps.welcome", { language: LANGUAGE_NAMES[code] ?? code })}
                </Badge>
              ))}
            </div>
          </div>
          <div className={styles.cardScores}>
            <MatchPill value={row.reciprocal_score} large />
            <FitBars
              mine={row.creator_side_score}
              theirs={row.brand_side_score}
              mineLabel={trans("matching.discover.forYou")}
              theirsLabel={trans("matching.discover.forThem")}
            />
          </div>
        </div>
        {row.review_reasons.length > 0 && (
          <ul className={styles.flags}>
            {row.review_reasons.map((flag) => (
              <li key={`${flag.rule}-${flag.detail}`}>
                <strong>{ruleName(flag.rule)}</strong>: {flag.detail}
              </li>
            ))}
          </ul>
        )}
        <InfoNotes notes={row.info} />
        <div className={styles.reason}>
          {searchLine ? <Search aria-hidden className={common.iconSmall} /> : <Sparkles aria-hidden className={common.iconSmall} />}
          {/* A flagged card lists its flags above; the one-line reason would only repeat the first. */}
          <p className={styles.reasonText}>{searchLine ?? (row.review_reasons.length === 0 ? row.reason : "")}</p>
          <Button variant="ghost" size="sm" disabled title={trans("matching.opps.laterHint")}>
            <Bookmark aria-hidden />
            {trans("matching.opps.save")}
          </Button>
          <Link to={paths.dashboard.match(row.campaign_id, row.creator_id)} className={buttonVariants({ variant: "outline", size: "sm" })}>
            {trans("matching.opps.open")}
            <ArrowRight aria-hidden />
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}

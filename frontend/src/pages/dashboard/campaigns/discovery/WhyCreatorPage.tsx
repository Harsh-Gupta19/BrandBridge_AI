import {
  ArrowRight,
  Bookmark,
  BookmarkCheck,
  ChevronLeft,
  ChevronRight,
  Info,
  Scale,
  Send,
  ShieldCheck,
} from "lucide-react";
import { useMemo } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useApi } from "@/hooks/useApi";
import { trans, type TranslationKey } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { Evidence, RecommendationItem } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "./Breadcrumb";
import { MatchBadge } from "./DualScore";
import { ExplanationCard } from "./ExplanationCard";
import { compactNumber, ordinal, percent, platformLabel, shortDate } from "./format";
import { useShortlist } from "./useShortlist";
import styles from "./WhyCreatorPage.module.scss";

const TOP_K = 75;
const STALE_DAYS = 30;
/** A second creator is worth showing when a plain average flatters them by this much. */
const CONTRAST_GAP = 0.03;

type EvidenceKind = "audience" | "topics" | "budget" | "profile" | "flag";
const KIND_ORDER: EvidenceKind[] = ["audience", "topics", "budget", "profile", "flag"];
const PART_LABELS: Record<string, TranslationKey> = {
  ml: "discovery.why.parts.ml",
  sem: "discovery.why.parts.sem",
  reach: "discovery.why.parts.reach",
  budget: "discovery.why.parts.budget",
  engagement: "discovery.why.parts.engagement",
  pay: "discovery.why.parts.pay",
  model: "discovery.why.parts.model",
  values: "discovery.why.parts.values",
  accepted: "discovery.why.parts.accepted",
  audience: "discovery.why.parts.audience",
  workload: "discovery.why.parts.workload",
};

interface EvidenceLine {
  kind: EvidenceKind;
  text: string;
  /** Where the fact came from. */
  source: string;
  /** The date the fact was read, when it has one. */
  readOn?: string;
}

function average(item: RecommendationItem): number | null {
  const { brand_side: sb, creator_side: sc } = item.scores;
  return sb !== null && sc !== null ? (sb + sc) / 2 : null;
}

/** One stored evidence row in plain words, with where it came from. */
function evidenceLine(e: Evidence, item: RecommendationItem): EvidenceLine {
  const c = item.creator;
  const value = e.value_numeric;
  if (e.kind === "WARNING") {
    const sure =
      value !== null
        ? ` · ${trans("discovery.why.evidenceFrom.sure", { pct: Math.round(value * 100) })}`
        : "";
    return {
      kind: "flag",
      text: e.value_text ?? trans("discovery.why.evidenceText.flag"),
      source: `${trans("discovery.why.evidenceFrom.flag")}${sure}`,
    };
  }
  if (e.kind === "METRIC") {
    const n = value !== null ? compactNumber(value) : "—";
    return {
      kind: "audience",
      text:
        e.label === "followers"
          ? e.value_text
            ? trans("discovery.why.evidenceText.followersOn", {
                n,
                platform: platformLabel(e.value_text),
              })
            : trans("discovery.why.evidenceText.followers", { n })
          : trans("discovery.why.evidenceText.engagement", {
              v: value !== null ? (value * 100).toFixed(1) : "—",
            }),
      source: c.verified
        ? trans("discovery.why.evidenceFrom.metricVerified")
        : trans("discovery.why.evidenceFrom.metricPublic"),
      readOn: c.as_of ?? undefined,
    };
  }
  if (e.kind === "SEMANTIC")
    return {
      kind: "topics",
      text: trans("discovery.why.evidenceText.similarity", { v: percent(value) }),
      source: trans("discovery.why.evidenceFrom.topics"),
    };
  if (e.label === "budget_headroom") {
    const quote = Number((e.value_text ?? "").replace(/^quote\s*/, ""));
    return {
      kind: "budget",
      text:
        e.value_text && Number.isFinite(quote) && quote > 0
          ? trans("discovery.why.evidenceText.budget", { amount: formatCurrency(quote) })
          : trans("discovery.why.evidenceText.budgetPlain"),
      source: trans("discovery.why.evidenceFrom.rates"),
    };
  }
  if (e.label === "format_coverage")
    return {
      kind: "profile",
      text: trans("discovery.why.evidenceText.formats", { v: percent(value) }),
      source: trans("discovery.why.evidenceFrom.rates"),
    };
  if (e.label === "language_overlap")
    return {
      kind: "profile",
      text: e.value_text
        ? trans("discovery.why.evidenceText.language", {
            list: e.value_text.toUpperCase(),
            v: percent(value),
          })
        : trans("discovery.why.evidenceText.languagePlain", { v: percent(value) }),
      source: trans("discovery.why.evidenceFrom.profile"),
    };
  return {
    kind: "profile",
    text: e.value_text
      ? trans("discovery.why.evidenceText.category", { list: e.value_text, v: percent(value) })
      : trans("discovery.why.evidenceText.categoryPlain", { v: percent(value) }),
    source: trans("discovery.why.evidenceFrom.profile"),
  };
}

// E02 · Why this creator: a checked sentence, the evidence behind it, the two sides apart.
export function WhyCreatorPage() {
  const { id = "", creatorId = "" } = useParams();
  const campaign = useApi((signal) => campaignService.get(signal, id), { immediate: true });
  const ranking = useApi((signal) => recommendationService.get(signal, id, TOP_K), {
    immediate: true,
  });
  const shortlist = useShortlist(id);
  const items = useMemo(() => ranking.data?.items ?? [], [ranking.data]);
  const index = useMemo(
    () => items.findIndex((r) => r.creator.id === creatorId),
    [items, creatorId],
  );
  const item: RecommendationItem | undefined = index >= 0 ? items[index] : undefined;
  const previous = index > 0 ? items[index - 1] : undefined;
  const next = index >= 0 && index < items.length - 1 ? items[index + 1] : undefined;
  // The creator a plain average flatters most: the reason the match is not an average.
  const contrast = useMemo(() => {
    let best: RecommendationItem | undefined;
    let bestGap = CONTRAST_GAP;
    for (const other of items) {
      const avg = average(other);
      if (other.creator.id === creatorId || avg === null || other.scores.reciprocal === null)
        continue;
      const gap = avg - other.scores.reciprocal;
      if (gap > bestGap) {
        best = other;
        bestGap = gap;
      }
    }
    return best;
  }, [items, creatorId]);

  if (ranking.error)
    return <ErrorScreen error={ranking.error} onRetry={() => void ranking.execute()} />;
  if (ranking.isLoading && !ranking.data) return <PageLoader />;
  if (!item)
    return (
      <section className={styles.root}>
        <ErrorScreen
          title={trans("discovery.why.notFoundTitle")}
          message={trans("discovery.why.notFoundBody")}
          error={new Error(trans("discovery.why.notFoundTitle"))}
        />
        <Link
          to={paths.dashboard.campaignRecommendations(id)}
          className={mergeClassProp(buttonVariants({ variant: "outline" }), styles.backLink)}
        >
          <ChevronLeft data-icon="inline-start" />
          {trans("discovery.why.backToList")}
        </Link>
      </section>
    );

  const c = item.creator;
  const components = item.components as Record<string, number | string | boolean>;
  const lines = item.evidence
    .map((e) => evidenceLine(e, item))
    .sort((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind));
  const sbParts = Object.entries(components).filter(
    ([k]) => k.startsWith("sb_") && k !== "sb_penalty",
  );
  const scParts = Object.entries(components).filter(([k]) => k.startsWith("sc_"));
  const sb = item.scores.brand_side;
  const sc = item.scores.creator_side;
  const stale =
    c.as_of !== null && Date.now() - new Date(c.as_of).getTime() > STALE_DAYS * 86_400_000;
  const shortlisted = shortlist.has(c.id);
  const tableRows = contrast ? [item, contrast] : [item];

  return (
    <section className={styles.root}>
      <Breadcrumb
        items={[
          { label: trans("nav.campaigns"), to: paths.dashboard.campaigns },
          { label: campaign.data?.title ?? "…", to: paths.dashboard.campaignDetail(id) },
          {
            label: trans("discovery.why.crumbDiscover"),
            to: paths.dashboard.campaignRecommendations(id),
          },
          { label: c.display_name },
        ]}
      />
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={styles.title}>
            {item.rank
              ? trans("discovery.why.title", { rank: ordinal(item.rank) })
              : trans("creatorView.whyThis")}
            <MatchBadge value={item.scores.reciprocal} large />
          </h1>
          <p className={common.pageDescription}>
            {[
              c.display_name,
              c.city,
              c.followers !== null
                ? trans("discovery.why.followersPart", { n: compactNumber(c.followers) })
                : null,
              ranking.data?.generated_at
                ? trans("discovery.why.matchedPart", {
                    when: shortDate(ranking.data.generated_at),
                  })
                : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <div className={common.rowWrap}>
          {previous ? (
            <Link
              to={paths.dashboard.campaignWhyCreator(id, previous.creator.id)}
              className={buttonVariants({ variant: "outline" })}
            >
              <ChevronLeft data-icon="inline-start" />
              {trans("discovery.why.previous", { name: previous.creator.display_name })}
            </Link>
          ) : null}
          {next ? (
            <Link
              to={paths.dashboard.campaignWhyCreator(id, next.creator.id)}
              className={buttonVariants({ variant: "outline" })}
            >
              {trans("discovery.why.next", { name: next.creator.display_name })}
              <ChevronRight data-icon="inline-end" />
            </Link>
          ) : null}
        </div>
      </header>

      <div className={styles.columns}>
        <div className={styles.main}>
          <ExplanationCard
            key={c.id}
            title={trans("discovery.why.sentenceTitle")}
            request={(signal, force) =>
              recommendationService.brandExplanation(signal, id, c.id, force)
            }
          />

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("discovery.why.evidenceTitle")}
              </CardTitle>
              <CardDescription>{trans("discovery.why.evidenceBody")}</CardDescription>
            </CardHeader>
            <CardContent>
              <ul className={styles.evidence}>
                {lines.map((line, i) => (
                  <li key={`${line.kind}-${i}`} className={styles.evidenceRow}>
                    <Badge
                      variant="secondary"
                      className={mergeClassProp(
                        styles.kind,
                        line.kind === "flag" ? common.badgeWarning : common.badgeSuccess,
                      )}
                    >
                      {trans(`discovery.why.evidenceKind.${line.kind}`)}
                    </Badge>
                    <span className={common.textColumn}>
                      <span className={styles.evidenceText}>{line.text}</span>
                      <span className={common.hint}>
                        {line.source}
                        {line.readOn ? (
                          <>
                            {" · "}
                            <span className={stale ? styles.stale : undefined}>
                              {trans("discovery.why.evidenceFrom.read", {
                                when: shortDate(line.readOn),
                              })}
                            </span>
                          </>
                        ) : null}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("discovery.why.twoSidesTitle")}
              </CardTitle>
              <CardDescription>{trans("discovery.why.twoSidesBody")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stackMedium}>
              <div className={styles.sides}>
                <div className={styles.sideBlock}>
                  <p className={styles.sideHead}>
                    <span>{trans("discovery.why.fitForYou")}</span>
                    <span className={styles.sideValueBrand}>{percent(sb)}</span>
                  </p>
                  <ul className={styles.parts}>
                    {sbParts.map(([k, v]) => (
                      <Part key={k} name={k.replace("sb_", "")} value={Number(v)} tone="brand" />
                    ))}
                    {Number(components.sb_penalty) > 0 ? (
                      <li className={styles.part}>
                        <span className={common.mutedText}>{trans("discovery.why.penalty")}</span>
                        <span />
                        <span className={styles.partValue}>
                          −{Math.round(Number(components.sb_penalty) * 100)}%
                        </span>
                      </li>
                    ) : null}
                  </ul>
                  <p className={common.hint}>{trans("discovery.why.brandSideHint")}</p>
                </div>
                <div className={styles.sideBlock}>
                  <p className={styles.sideHead}>
                    <span>{trans("discovery.why.fitFor", { name: c.display_name })}</span>
                    <span className={styles.sideValueCreator}>{percent(sc)}</span>
                  </p>
                  <ul className={styles.parts}>
                    {scParts.map(([k, v]) => (
                      <Part key={k} name={k.replace("sc_", "")} value={Number(v)} tone="creator" />
                    ))}
                  </ul>
                  <p className={common.hint}>{trans("discovery.why.creatorSideHint")}</p>
                </div>
              </div>
              <Alert className={common.calloutMuted}>
                <Info aria-hidden />
                <AlertDescription>
                  {trans("discovery.why.leansLower", {
                    match: percent(item.scores.reciprocal),
                    brand: percent(sb),
                    creator: percent(sc),
                  })}
                </AlertDescription>
              </Alert>
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Scale className={common.iconMuted} aria-hidden />
                {trans("discovery.why.averageTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stack}>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{trans("discovery.why.average.creator")}</TableHead>
                    <TableHead className={styles.number}>
                      {trans("discovery.why.average.you")}
                    </TableHead>
                    <TableHead className={styles.number}>
                      {trans("discovery.why.average.them")}
                    </TableHead>
                    <TableHead className={styles.number}>
                      {trans("discovery.why.average.avg")}
                    </TableHead>
                    <TableHead className={styles.number}>
                      {trans("discovery.why.average.match")}
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {tableRows.map((row) => (
                    <TableRow
                      key={row.creator.id}
                      className={row === item ? styles.currentRow : undefined}
                    >
                      <TableCell className={styles.creatorCell}>
                        <span className={styles.creatorName}>{row.creator.display_name}</span>
                        <span className={common.hint}>
                          {trans("discovery.why.average.rank", { rank: row.rank ?? "—" })}
                        </span>
                      </TableCell>
                      <TableCell className={styles.number}>
                        {percent(row.scores.brand_side)}
                      </TableCell>
                      <TableCell className={styles.number}>
                        {percent(row.scores.creator_side)}
                      </TableCell>
                      <TableCell className={styles.number}>{percent(average(row))}</TableCell>
                      <TableCell
                        className={mergeClassProp(
                          styles.number,
                          styles.matchCell,
                          row !== item && styles.matchCellLow,
                        )}
                      >
                        {percent(row.scores.reciprocal)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <p className={common.mutedText}>
                {contrast
                  ? trans("discovery.why.average.contrast", {
                      name: contrast.creator.display_name,
                      avg: percent(average(contrast)),
                      match: percent(contrast.scores.reciprocal),
                    })
                  : trans("discovery.why.averageBody", {
                      avg: percent(average(item)),
                      match: percent(item.scores.reciprocal),
                    })}
              </p>
            </CardContent>
          </Card>

          <Alert className={common.calloutMuted}>
            <ShieldCheck aria-hidden />
            <AlertTitle>{trans("discovery.why.checkTitle")}</AlertTitle>
            <AlertDescription>{trans("discovery.why.checkBody")}</AlertDescription>
          </Alert>

          <Card className={common.cardRoomy}>
            <CardContent className={common.stackSmall}>
              <Link
                to={paths.dashboard.campaignInvite(id, [c.id])}
                className={buttonVariants({ size: "lg" })}
              >
                <Send data-icon="inline-start" />
                {trans("discovery.why.invite", { name: c.display_name })}
              </Link>
              <Button
                type="button"
                variant="outline"
                size="lg"
                aria-pressed={shortlisted}
                onClick={() => shortlist.toggle(c.id)}
              >
                {shortlisted ? (
                  <BookmarkCheck data-icon="inline-start" />
                ) : (
                  <Bookmark data-icon="inline-start" />
                )}
                {shortlisted
                  ? trans("discovery.why.removeShortlist")
                  : trans("discovery.why.addShortlist")}
              </Button>
              <Link
                to={paths.dashboard.creatorDetailFor(c.id, id)}
                className={buttonVariants({ variant: "ghost" })}
              >
                {trans("discovery.why.openProfile")}
                <ArrowRight data-icon="inline-end" />
              </Link>
              <p className={common.hint}>
                {[
                  shortlisted
                    ? trans("discovery.why.onShortlist", { count: shortlist.ids.length })
                    : null,
                  c.bundle_total != null
                    ? `${trans("discovery.list.totalAtCard")}: ${formatCurrency(c.bundle_total)}`
                    : c.quote !== null
                      ? trans("discovery.why.cheapestRate", { amount: formatCurrency(c.quote) })
                      : null,
                ]
                  .filter(Boolean)
                  .join(" ")}
              </p>
            </CardContent>
          </Card>
        </aside>
      </div>
    </section>
  );
}

function Part({ name, value, tone }: { name: string; value: number; tone: "brand" | "creator" }) {
  const width = Math.round(Math.max(0, Math.min(1, value)) * 100);
  const key = PART_LABELS[name];
  return (
    <li className={styles.part}>
      <span className={common.mutedText}>{key ? trans(key) : name.replace(/_/g, " ")}</span>
      <span className={styles.partBar} aria-hidden>
        <span
          className={tone === "brand" ? styles.partFillBrand : styles.partFillCreator}
          style={{ width: `${width}%` }}
        />
      </span>
      <span className={styles.partValue}>{percent(value)}</span>
    </li>
  );
}

export { WhyCreatorPage as Component };

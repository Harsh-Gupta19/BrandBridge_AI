import { ArrowRight, ChevronLeft, ChevronRight, Scale, Send, ShieldCheck } from "lucide-react";
import { useMemo } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { Evidence, RecommendationItem } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";

import { Breadcrumb } from "./Breadcrumb";
import { MatchBadge } from "./DualScore";
import { ExplanationCard } from "./ExplanationCard";
import { compactNumber, percent } from "./format";
import styles from "./WhyCreatorPage.module.scss";

const TOP_K = 75;
const SHOWN_FEATURES = [
  "category_overlap",
  "semantic_overall",
  "format_coverage",
  "platform_coverage",
  "language_overlap",
  "country_match",
  "budget_headroom",
  "engagement_rate",
  "log_followers",
  "profile_completeness",
  "verified_account",
  "has_collab_history",
] as const;

function featureLabel(name: string) {
  return trans(`discovery.features.${name}` as never) || name.replace(/_/g, " ");
}

function evidenceText(e: Evidence): string {
  const label = featureLabel(e.label);
  if (e.kind === "WARNING") return e.value_text ?? label;
  if (e.label === "followers")
    return `${e.value_numeric !== null ? compactNumber(e.value_numeric) : "—"} ${label.toLowerCase()}${e.value_text ? ` · ${e.value_text}` : ""}`;
  if (e.label === "engagement_rate")
    return `${e.value_numeric !== null ? (e.value_numeric * 100).toFixed(1) : "—"} % ${label.toLowerCase()}`;
  if (e.label === "budget_headroom" && e.value_text)
    return `${label}: ${e.value_text.replace(/^quote\s*/, "")}`;
  return `${label}${e.value_text ? ` · ${e.value_text}` : ""}${e.value_numeric !== null ? ` · ${e.value_numeric.toFixed(2)}` : ""}`;
}

// E02 · Why this creator: a checked sentence, the evidence behind it, the two sides apart.
export function WhyCreatorPage() {
  const { id = "", creatorId = "" } = useParams();
  const campaign = useApi((signal) => campaignService.get(signal, id), { immediate: true });
  const ranking = useApi((signal) => recommendationService.get(signal, id, TOP_K), {
    immediate: true,
  });
  const items = useMemo(() => ranking.data?.items ?? [], [ranking.data]);
  const index = useMemo(
    () => items.findIndex((r) => r.creator.id === creatorId),
    [items, creatorId],
  );
  const item: RecommendationItem | undefined = index >= 0 ? items[index] : undefined;
  const previous = index > 0 ? items[index - 1] : undefined;
  const next = index >= 0 && index < items.length - 1 ? items[index + 1] : undefined;

  if (ranking.error)
    return <ErrorScreen error={ranking.error} onRetry={() => void ranking.execute()} />;
  if (ranking.isLoading && !ranking.data) return <PageLoader />;
  if (!item)
    return (
      <ErrorScreen
        title={trans("discovery.why.notFoundTitle")}
        message={trans("discovery.why.notFoundBody")}
        error={new Error(trans("discovery.why.notFoundTitle"))}
      />
    );

  const c = item.creator;
  const components = item.components as Record<string, number | string | boolean>;
  const warnings = item.evidence.filter((e) => e.kind === "WARNING");
  const evidence = item.evidence.filter((e) => e.kind !== "WARNING");
  const sbParts = Object.entries(components).filter(
    ([k]) => k.startsWith("sb_") && k !== "sb_penalty",
  );
  const scParts = Object.entries(components).filter(([k]) => k.startsWith("sc_"));
  const sb = item.scores.brand_side;
  const sc = item.scores.creator_side;
  const avg = sb !== null && sc !== null ? (sb + sc) / 2 : null;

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
            {trans("discovery.why.title", { rank: item.rank ?? 0 })}
            <MatchBadge value={item.scores.reciprocal} large />
          </h1>
          <p className={common.pageDescription}>
            {trans("discovery.why.subtitle", {
              name: c.display_name,
              city: c.city ?? "—",
              followers: c.followers !== null ? compactNumber(c.followers) : "—",
              when: c.as_of ? new Date(c.as_of).toLocaleDateString() : "—",
            })}
          </p>
        </div>
        <div className={common.rowWrap}>
          {previous ? (
            <Link
              to={paths.dashboard.campaignWhyCreator(id, previous.creator.id)}
              className={buttonVariants({ variant: "outline", size: "sm" })}
            >
              <ChevronLeft data-icon="inline-start" />
              {trans("discovery.why.previous", { name: previous.creator.display_name })}
            </Link>
          ) : null}
          {next ? (
            <Link
              to={paths.dashboard.campaignWhyCreator(id, next.creator.id)}
              className={buttonVariants({ variant: "outline", size: "sm" })}
            >
              {trans("discovery.why.next", { name: next.creator.display_name })}
              <ChevronRight data-icon="inline-end" />
            </Link>
          ) : null}
        </div>
      </header>

      <div className={styles.columns}>
        <div className={common.stack}>
          <ExplanationCard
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
                {[...evidence, ...warnings].map((e) => (
                  <li key={e.kind + e.label + (e.value_text ?? "")} className={styles.evidenceRow}>
                    <Badge
                      variant={e.kind === "WARNING" ? "default" : "secondary"}
                      className={e.kind === "WARNING" ? common.badgeWarning : undefined}
                    >
                      {trans(`discovery.why.evidenceSource.${e.kind}` as never) || e.kind}
                    </Badge>
                    <span className={common.textColumn}>
                      <span>{evidenceText(e)}</span>
                      <span className={common.hint}>
                        {e.kind === "METRIC"
                          ? `${c.verified ? "verified via platform" : "self-reported"} · read ${c.as_of ? new Date(c.as_of).toLocaleDateString() : "—"}`
                          : e.kind === "SEMANTIC"
                            ? "cosine between the brief and the creator's posts"
                            : e.kind === "WARNING"
                              ? "rule flag · policy flags rather than excludes"
                              : "declared on the profile"}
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
            <CardContent className={common.stack}>
              <div className={styles.sides}>
                <div>
                  <p className={styles.sideHead}>
                    <span>
                      {trans("discovery.why.fitFor", {
                        name: trans("discovery.dual.forYou").toLowerCase(),
                      })}
                    </span>
                    <span className={styles.sideValueBrand}>{percent(sb)}</span>
                  </p>
                  <ul className={styles.parts}>
                    {sbParts.map(([k, v]) => (
                      <Part key={k} label={k.replace("sb_", "")} value={Number(v)} tone="brand" />
                    ))}
                    {Number(components.sb_penalty) > 0 ? (
                      <li className={styles.part}>
                        <span>{trans("discovery.why.penalty")}</span>
                        <span />
                        <span className={common.numeric}>
                          −{Number(components.sb_penalty).toFixed(2)}
                        </span>
                      </li>
                    ) : null}
                  </ul>
                  <p className={common.hint}>{trans("discovery.why.brandSideHint")}</p>
                </div>
                <div>
                  <p className={styles.sideHead}>
                    <span>{trans("discovery.why.fitFor", { name: c.display_name })}</span>
                    <span className={styles.sideValueCreator}>{percent(sc)}</span>
                  </p>
                  <ul className={styles.parts}>
                    {scParts.map(([k, v]) => (
                      <Part key={k} label={k.replace("sc_", "")} value={Number(v)} tone="creator" />
                    ))}
                  </ul>
                  <p className={common.hint}>{trans("discovery.why.creatorSideHint")}</p>
                </div>
              </div>
              <p className={common.calloutMuted}>
                {trans("discovery.why.leansLower", {
                  match: percent(item.scores.reciprocal),
                  brand: percent(sb),
                  creator: percent(sc),
                })}
              </p>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("discovery.why.featuresTitle")}
              </CardTitle>
              <CardDescription>{trans("discovery.why.featuresBody")}</CardDescription>
            </CardHeader>
            <CardContent>
              <ul className={styles.parts}>
                {SHOWN_FEATURES.filter((f) => f in components).map((f) => (
                  <li key={f} className={styles.part}>
                    <span>{featureLabel(f)}</span>
                    <span />
                    <span className={common.numeric}>{Number(components[f]).toFixed(2)}</span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>

        <aside className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Scale className={common.iconMuted} aria-hidden />
                {trans("discovery.why.averageTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className={common.hint}>
                {trans("discovery.why.averageBody", {
                  avg: percent(avg),
                  match: percent(item.scores.reciprocal),
                })}
              </p>
            </CardContent>
          </Card>

          <div className={common.calloutMuted}>
            <p className={styles.noteTitle}>
              <ShieldCheck className={common.iconSuccess} aria-hidden />
              {trans("discovery.why.checkTitle")}
            </p>
            <p className={common.hint}>{trans("discovery.why.checkBody")}</p>
          </div>

          <Card className={common.cardRoomy}>
            <CardContent className={common.stackSmall}>
              <Link
                to={paths.dashboard.campaignInvite(id, [c.id])}
                className={buttonVariants({ size: "lg" })}
              >
                <Send data-icon="inline-start" />
                {trans("discovery.why.invite", { name: c.display_name })}
              </Link>
              <Link
                to={paths.dashboard.creatorDetailFor(c.id, id)}
                className={buttonVariants({ variant: "outline" })}
              >
                {trans("discovery.why.openProfile")}
                <ArrowRight data-icon="inline-end" />
              </Link>
              {c.quote !== null ? (
                <p className={common.hint}>
                  {trans("discovery.list.cardRate")}: {formatCurrency(c.quote)}
                </p>
              ) : null}
            </CardContent>
          </Card>
        </aside>
      </div>
    </section>
  );
}

function Part({ label, value, tone }: { label: string; value: number; tone: "brand" | "creator" }) {
  const width = Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <li className={styles.part}>
      <span>{label.replace(/_/g, " ")}</span>
      <span className={styles.partBar} aria-hidden>
        <span
          className={tone === "brand" ? styles.partFillBrand : styles.partFillCreator}
          style={{ width: `${width}%` }}
        />
      </span>
      <span className={common.numeric}>{percent(value)}</span>
    </li>
  );
}

export { WhyCreatorPage as Component };

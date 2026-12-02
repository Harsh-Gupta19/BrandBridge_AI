import { ArrowRight, BadgeCheck, Building2, ChevronLeft, ChevronRight, CircleAlert, CircleCheck, Quote, Scale, Send, Sparkles, ThumbsDown, TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { isAiChainsEnabled } from "@/features/ai/flags";
import { BriefInShort } from "@/features/ai/BriefInShort";
import { InASentence, NumberCheckNote } from "@/features/ai/InASentence";
import { deliverableLabel } from "@/features/campaigns/campaignFlow";
import { AskAboutRulesButton } from "@/features/knowledgeCampaigns/AskAboutRulesButton";
import { InfoNotes } from "@/features/matching/InfoNotes";
import { ShortlistActions } from "@/features/matching/ShortlistActions";
import { Crumbs, FitBars, InitialsAvatar, MatchPill } from "@/features/matching/MatchParts";
import {
  adjustmentLabel,
  coveredByBundle,
  dateWindow,
  featureName,
  intentName,
  modelName,
  outcomeName,
  percent,
  rupees,
  ruleName,
  score,
  shortDate,
  signedRupees,
  sourceName,
  toneOf,
  topIntents,
} from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import type { Deliverable } from "@/services/Campaigns/types";
import { matchingService } from "@/services/Matching/matchingService";
import type { Components, Feature, MatchDetail } from "@/services/Matching/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./MatchPage.module.scss";

/** E02 (the campaign's brand) and B12 (the creator): one route, shaped by the API's `view`. */
export function MatchPage() {
  const { campaignId = "", creatorId = "" } = useParams();
  const match = useApi(matchingService.match);
  const { execute } = match;
  useEffect(() => {
    void execute(campaignId, creatorId);
  }, [execute, campaignId, creatorId]);

  if (match.error)
    return <ErrorScreen error={match.error} onRetry={() => void execute(campaignId, creatorId)} />;
  if (!match.data) return <PageLoader />;
  return match.data.view === "creator" ? <CreatorView data={match.data} /> : <BrandView data={match.data} />;
}

const ordinal = (n: number | null): string => {
  if (n == null) return "–";
  const tail = n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${tail}`;
};

function Flags({ data }: { data: MatchDetail }) {
  if (data.review_reasons.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{trans("matching.match.flags")}</CardTitle>
      </CardHeader>
      <CardContent>
        <ul className={styles.flags}>
          {data.review_reasons.map((flag) => (
            <li key={`${flag.rule}-${flag.detail}`}>
              <TriangleAlert aria-hidden className={common.iconSmall} />
              <strong>{ruleName(flag.rule)}</strong>: {flag.detail}
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

/** E02 Discover · Why this creator (v8 / v9 layout). */
function BrandView({ data }: { data: MatchDetail }) {
  const components = data.components;
  const id = data.campaign_id;
  const name = data.creator_name ?? data.creator_id;
  const sb = data.brand_side_score ?? 0;
  const before = data.neighbours.find((n) => n.rank != null && data.rank != null && n.rank < data.rank);
  const after = data.neighbours.find((n) => n.rank != null && data.rank != null && n.rank > data.rank);
  return (
    <div className={styles.root}>
      <Crumbs
        items={[
          { label: trans("matching.discover.crumbCampaigns"), to: paths.dashboard.campaigns },
          { label: data.terms?.campaign_title ?? "—", to: paths.dashboard.campaignDetail(id) },
          { label: trans("matching.discover.crumbDiscover"), to: paths.dashboard.campaignRecommendations(id) },
          { label: name },
        ]}
      />
      <header className={styles.header}>
        <div className={common.stackTight}>
          <h1 className={styles.headline}>
            {trans("matching.match.titleBrand")}: {name}
            <MatchPill value={data.reciprocal_score} label={false} large />
            <Badge variant="outline" className={data.status === "eligible" ? common.badgeSuccess : common.badgeWarning}>
              {trans(`matching.status.${data.status}`)}
            </Badge>
            {data.verified && (
              <Badge variant="outline" className={styles.verified}>
                <BadgeCheck aria-hidden />
                {trans("matching.verified")}
              </Badge>
            )}
          </h1>
          <p className={common.pageDescription}>
            {[trans("matching.detail.whyRanked", { rank: ordinal(data.rank) }), trans("matching.detail.matchedOn", { date: shortDate(data.computed_at) })].join(" · ")}
          </p>
        </div>
        <div className={common.rowWrap}>
          {before && (
            <Link to={paths.dashboard.match(id, before.creator_id)} className={buttonVariants({ variant: "outline" })}>
              <ChevronLeft aria-hidden />
              {trans("matching.detail.rankLabel", { rank: before.rank ?? "–" })}
            </Link>
          )}
          {after && (
            <Link to={paths.dashboard.match(id, after.creator_id)} className={buttonVariants({ variant: "outline" })}>
              {trans("matching.detail.rankLabel", { rank: after.rank ?? "–" })}
              <ChevronRight aria-hidden />
            </Link>
          )}
        </div>
      </header>
      {components.gate?.state === "BELOW" && <p className={common.hint}>{trans("matching.unlikely")}</p>}
      <InfoNotes notes={components.info} />

      <div className={styles.layout}>
        <div className={styles.main}>
          {isAiChainsEnabled() && <InASentence campaignId={id} creatorId={data.creator_id} />}
          <Flags data={data} />
          <EvidenceCard data={data} />
          <Card>
            <CardHeader>
              <CardTitle>{trans("matching.detail.sidesTitle")}</CardTitle>
              <CardDescription>{trans("matching.detail.sidesHint")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.sides}>
              <div className={styles.columns}>
                {components.brand.length > 0 && (
                  <Contributions title={trans("matching.match.brandSide")} features={components.brand} total={sb} />
                )}
                <Contributions title={trans("matching.match.creatorSide")} features={components.creator} total={data.creator_side_score} />
              </div>
              <p className={styles.summary}>
                {trans("matching.detail.sidesSummary", {
                  match: percent(data.reciprocal_score),
                  mine: percent(sb),
                  theirs: percent(data.creator_side_score),
                })}
              </p>
            </CardContent>
          </Card>
          <PriceBlock components={components} own={false} />
          <ContentBlock data={data} own={false} />
          <RulesBlock rules={components.rules} />
        </div>

        <aside className={styles.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Scale aria-hidden className={common.iconMuted} />
                {trans("matching.detail.averageTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <table className={styles.compare}>
                <thead>
                  <tr>
                    <th>{trans("matching.detail.colCreator")}</th>
                    <th>{trans("matching.detail.colYou")}</th>
                    <th>{trans("matching.detail.colThem")}</th>
                    <th>{trans("matching.detail.colAvg")}</th>
                    <th>{trans("matching.detail.colMatch")}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr className={styles.compareSelf}>
                    <td>
                      {name}
                      <span className={common.hint}>{trans("matching.detail.rankLabel", { rank: data.rank ?? "–" })}</span>
                    </td>
                    <td>{percent(sb)}%</td>
                    <td>{percent(data.creator_side_score)}%</td>
                    <td>{percent((sb + data.creator_side_score) / 2)}%</td>
                    <td className={styles.compareMatch}>{percent(data.reciprocal_score)}%</td>
                  </tr>
                  {data.neighbours.map((n) => (
                    <tr key={n.creator_id}>
                      <td>
                        <Link to={paths.dashboard.match(id, n.creator_id)} className={common.link}>
                          {trans("matching.detail.rankLabel", { rank: n.rank ?? "–" })}
                        </Link>
                      </td>
                      <td>–</td>
                      <td>–</td>
                      <td>–</td>
                      <td className={styles.compareMatch}>{percent(n.reciprocal_score)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className={styles.body}>{trans("matching.detail.averageText")}</p>
            </CardContent>
          </Card>
          {isAiChainsEnabled() && <NumberCheckNote />}
          <Card>
            <CardContent className={styles.actions}>
              <ShortlistActions campaignId={id} creatorId={data.creator_id} ranked={data.rank != null} layout="detail" />
              <Link to={paths.dashboard.campaignCreator(id, data.creator_id)} className={buttonVariants({ variant: "ghost" })}>
                {trans("matching.detail.fullProfile")}
                <ArrowRight aria-hidden />
              </Link>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

function EvidenceCard({ data }: { data: MatchDetail }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{trans("matching.detail.evidenceTitle")}</CardTitle>
        <CardDescription>{trans("matching.detail.evidenceHint")}</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className={styles.evidence}>
          {data.evidence
            .filter((item) => item.kind !== "INFO")
            .map((item) => (
              <li key={item.id} className={styles.evidenceItem}>
                <Badge variant="outline" className={styles.kind}>
                  {item.kind.charAt(0) + item.kind.slice(1).toLowerCase()}
                </Badge>
                <span className={styles.evidenceText}>
                  {item.label}
                  {item.value_text ? `: ${item.value_text}` : ""}
                  {item.value_numeric != null && !item.value_text ? `: ${item.value_numeric.toLocaleString("en-IN")}` : ""}
                </span>
                <Badge variant="outline" className={item.source === "oauth" ? styles.verified : undefined}>
                  {sourceName(item.source)}
                </Badge>
              </li>
            ))}
        </ul>
      </CardContent>
    </Card>
  );
}

/** B12 Creator campaign detail (v9 layout). */
function CreatorView({ data }: { data: MatchDetail }) {
  const components = data.components;
  const terms = data.terms;
  const brand = terms?.brand_name ?? "—";
  const lines = terms?.price_lines ?? [];
  // The server's card total (her bundle and minimum included), never a sum made here: the same
  // number as C01 / C02 / E05. The adjustment rows make the table add up to it.
  const adjustments = terms?.price_adjustments ?? [];
  const inBundle = coveredByBundle(adjustments);
  const cardTotal = terms?.card_total ?? null;
  const cap = terms?.budget_per_creator ?? null;
  const sb = data.brand_side_score;
  const capNote =
    cardTotal == null || cap == null || lines.length === 0
      ? null
      : Math.abs(cap - cardTotal) < 1
        ? trans("matching.detail.atCap")
        : cap > cardTotal
          ? trans("matching.detail.underCap", { amount: rupees(cap - cardTotal) })
          : trans("matching.detail.overCap", { amount: rupees(cardTotal - cap) });
  return (
    <div className={styles.root}>
      <Crumbs items={[{ label: trans("matching.detail.opportunities"), to: paths.dashboard.opportunities }, { label: terms?.campaign_title ?? "—" }]} />
      <header className={styles.header}>
        <div className={styles.campaignHead}>
          <InitialsAvatar name={brand} tone={toneOf(terms?.brand_id ?? data.campaign_id)} square />
          <div className={common.stackTight}>
            <h1 className={styles.headline}>
              {terms?.campaign_title ?? trans("matching.match.titleCreator")}
              <Badge variant="outline" className={data.status === "eligible" ? common.badgeSuccess : common.badgeWarning}>
                {trans(`matching.status.${data.status}`)}
              </Badge>
            </h1>
            <p className={common.pageDescription}>
              {[brand, terms?.brand_city, dateWindow(terms?.starts_on, terms?.ends_on)].filter(Boolean).join(" · ")}
            </p>
          </div>
        </div>
        <div className={styles.headActions}>
          <MatchPill value={data.reciprocal_score} large />
          <Button variant="outline" disabled title={trans("matching.detail.applyLater")}>
            <ThumbsDown aria-hidden />
            {trans("matching.detail.notForMe")}
          </Button>
          {/* B12 → C01 Apply to a campaign. */}
          <Link to={paths.dashboard.opportunityApply(data.campaign_id)} className={buttonVariants()}>
            <Send aria-hidden />
            {trans("matching.detail.apply")}
          </Link>
        </div>
      </header>
      <InfoNotes notes={components.info} />

      <div className={styles.layout}>
        <div className={styles.main}>
          {/* AI on B12 (owner's choice beyond the v10 spec): why it suits the creator and the
              brief in short. Each card hides itself unless the AI wrote it; the brief below
              stays word for word. */}
          {isAiChainsEnabled() && (
            <>
              <InASentence campaignId={data.campaign_id} creatorId={data.creator_id} reader="creator" />
              {terms?.brief && <BriefInShort campaignId={data.campaign_id} creatorId={data.creator_id} />}
            </>
          )}
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Quote aria-hidden className={common.iconMuted} />
                {trans("matching.detail.briefTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              {terms?.brief && <blockquote className={styles.brief}>{terms.brief}</blockquote>}
              <p className={common.hint}>{trans("matching.detail.briefHint")}</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{trans("matching.detail.askingTitle")}</CardTitle>
              <CardDescription>{trans("matching.detail.askingHint")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <table className={styles.priceTable}>
                <thead>
                  <tr>
                    <th>{trans("matching.detail.colDeliverable")}</th>
                    <th>{trans("matching.detail.colQty")}</th>
                    <th>{trans("matching.detail.colRate")}</th>
                    <th>{trans("matching.detail.colLine")}</th>
                  </tr>
                </thead>
                <tbody>
                  {lines.map((line) => (
                    <tr key={line.content_type}>
                      <td>{deliverableLabel(line.content_type as Deliverable)}</td>
                      <td>{line.count}</td>
                      <td>{line.rate != null ? `₹${rupees(line.rate)}` : trans("matching.detail.noRate")}</td>
                      <td>
                        {line.total != null
                          ? `₹${rupees(line.total)}`
                          : inBundle
                            ? trans("matching.card.inBundle")
                            : "–"}
                      </td>
                    </tr>
                  ))}
                  {adjustments.map((adjustment) => (
                    <tr key={`${adjustment.kind}-${adjustment.label ?? ""}`} className={styles.adjustmentRow}>
                      <td colSpan={3}>{adjustmentLabel(adjustment)}</td>
                      <td>{signedRupees(adjustment.amount)}</td>
                    </tr>
                  ))}
                  <tr className={styles.totalRow}>
                    <td colSpan={3}>{trans("matching.detail.cardTotal")}</td>
                    <td>{cardTotal != null && lines.length ? `₹${rupees(cardTotal)}` : "–"}</td>
                  </tr>
                  {cap != null && (
                    <tr className={styles.capRow}>
                      <td colSpan={3}>{trans("matching.detail.theirCap")}</td>
                      <td>₹{rupees(cap)}</td>
                    </tr>
                  )}
                </tbody>
              </table>
              {capNote && (
                <p className={styles.capNote}>
                  <CircleCheck aria-hidden className={common.iconSmall} />
                  {capNote}
                </p>
              )}
              {terms && <Terms data={data} />}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{trans("matching.detail.rulesTitle")}</CardTitle>
              <CardDescription>{trans("matching.detail.rulesHint")}</CardDescription>
            </CardHeader>
            <CardContent>
              {terms?.rules?.length ? (
                <ul className={styles.ruleList}>
                  {terms.rules.map((rule) => (
                    <li key={rule}>
                      <CircleAlert aria-hidden className={common.iconSmall} />
                      {rule}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className={common.hint}>{trans("matching.detail.noRules")}</p>
              )}
            </CardContent>
          </Card>
          <ContentBlock data={data} own />
        </div>

        <aside className={styles.side}>
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Sparkles aria-hidden className={common.iconMuted} />
                {trans("matching.detail.suitsTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <div className={styles.suitsScores}>
                <MatchPill value={data.reciprocal_score} label={false} large />
                <FitBars
                  mine={data.creator_side_score}
                  theirs={sb}
                  mineLabel={trans("matching.discover.forYou")}
                  theirsLabel={trans("matching.discover.forThem")}
                />
              </div>
              <p className={common.hint}>
                {trans("matching.detail.suitsSummary", {
                  match: percent(data.reciprocal_score),
                  mine: percent(data.creator_side_score),
                  theirs: percent(sb),
                  brand,
                })}
              </p>
              <Contributions title={trans("matching.match.creatorSideOwn")} features={components.creator} total={data.creator_side_score} />
            </CardContent>
          </Card>
          {data.review_reasons.length > 0 && (
            <div className={styles.weighing}>
              <TriangleAlert aria-hidden className={common.iconSmall} />
              <div>
                <p className={styles.weighingTitle}>{trans("matching.detail.weighingTitle")}</p>
                <ul className={styles.weighingList}>
                  {data.review_reasons.map((flag) => (
                    <li key={`${flag.rule}-${flag.detail}`}>
                      <strong>{ruleName(flag.rule)}</strong>: {flag.detail}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}
          <Card>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Building2 aria-hidden className={common.iconMuted} />
                {trans("matching.detail.aboutTitle", { brand })}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackTight}>
              <dl className={styles.about}>
                {terms?.brand_city && (
                  <div>
                    <dt>{trans("matching.detail.basedIn")}</dt>
                    <dd>{terms.brand_city}</dd>
                  </div>
                )}
                {terms?.payment_terms_days != null && (
                  <div>
                    <dt>{trans("matching.detail.paysWithin")}</dt>
                    <dd>{trans("matching.detail.paysDays", { days: terms.payment_terms_days })}</dd>
                  </div>
                )}
              </dl>
              {/* v9 B12: [ Ask about their rules ] (→ B15, RAG flag) and Brand page → (→ B16). */}
              <div className={styles.aboutActions}>
                <AskAboutRulesButton campaignId={data.campaign_id} />
                {terms && terms.brand_page_published ? (
                  <Link className={common.link} to={paths.dashboard.brandPublic(terms.brand_id)}>
                    {trans("matching.match.brandLink")}
                  </Link>
                ) : (
                  <p className={common.mutedText}>
                    {terms?.brand_name && <strong>{terms.brand_name}</strong>} {trans("matching.match.brandUnpublished")}
                  </p>
                )}
              </div>
            </CardContent>
          </Card>
          <p className={common.hint}>{trans("matching.detail.applyLater")}</p>
        </aside>
      </div>
    </div>
  );
}

/** Contribution bars: each feature's weight × value, as the API computed it. They add up to the
 * side's score. */
export function Contributions({
  title,
  features,
  total,
}: {
  title: string;
  features: Feature[];
  total: number;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className={styles.sideTitle}>
          <span>{title}</span>
          <span className={styles.sideScore}>{score(total)}</span>
        </CardTitle>
      </CardHeader>
      <CardContent>
        <ul className={styles.bars}>
          {features.map((f) => (
            <li key={f.name} className={styles.bar} data-testid={`bar-${f.name}`}>
              <div className={styles.barLabel}>
                <span>{featureName(f.name)}</span>
                <span className={styles.barValue}>{f.contribution.toFixed(3)}</span>
              </div>
              <div className={styles.barTrack}>
                <div
                  className={mergeClassProp(styles.barFill, f.confidence === 0 && styles.barMissing)}
                  style={{ width: `${Math.max(0, Math.min(100, f.contribution * 100))}%` }}
                />
              </div>
              {f.confidence === 0 && <span className={common.hint}>{trans("matching.match.missing")}</span>}
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

function PriceBlock({ components, own }: { components: Components; own: boolean }) {
  const price = components.price;
  if (!price) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{trans("matching.match.price")}</CardTitle>
      </CardHeader>
      <CardContent className={common.stackTight}>
        {price.band === "PRICE_UNKNOWN" || price.ask == null ? (
          <p>{trans("matching.match.priceUnknown")}</p>
        ) : (
          <>
            {own ? (
              <p>{trans("matching.match.earnings", { amount: rupees(price.ask) })}</p>
            ) : (
              <p>{trans("matching.match.ask", { amount: rupees(price.ask) })}</p>
            )}
            {!own && price.budget != null && (
              <p>{trans("matching.match.budget", { amount: rupees(price.budget) })}</p>
            )}
            {!own && price.band === "NO_BUDGET" && <p className={common.hint}>{trans("matching.match.noCap")}</p>}
            {!own && price.limit != null && price.budget != null && (
              <p>
                {trans("matching.match.limit", {
                  amount: rupees(price.limit),
                  pct: Math.round(((price.limit - price.budget) / price.budget) * 100),
                })}
              </p>
            )}
            {!own && (price.overrun_inr ?? 0) > 0 && (
              <p>
                {trans("matching.match.overrun", {
                  amount: rupees(price.overrun_inr),
                  pct: Math.round(price.overrun_pct ?? 0),
                })}
              </p>
            )}
            {!own && <p className={common.hint}>{trans("matching.stretchNote")}</p>}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function ContentBlock({ data, own }: { data: MatchDetail; own: boolean }) {
  const intent = data.components.content.intent;
  const used = data.content !== "not_used_yet" && data.components.content.used;
  let line = trans("matching.match.contentNotUsed");
  if (used && intent?.creator_shares) {
    const wanted = topIntents(intent.wanted).join(", ");
    const [topId, topShare] = Object.entries(intent.creator_shares).sort((a, b) => b[1] - a[1])[0] ?? [];
    line = topId
      ? trans(own ? "matching.match.intentOwn" : "matching.match.intent", {
          wanted,
          share: percent(topShare),
          mine: intentName(topId),
        })
      : line;
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>{trans("matching.match.content")}</CardTitle>
      </CardHeader>
      <CardContent>
        <p className={used ? undefined : common.mutedText}>{line}</p>
      </CardContent>
    </Card>
  );
}

function RulesBlock({ rules }: { rules: Components["rules"] }) {
  const order = ["FAIL", "REVIEW", "PASS", "SKIPPED"] as const;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{trans("matching.match.rules")}</CardTitle>
      </CardHeader>
      <CardContent className={styles.rules}>
        {order
          .filter((outcome) => rules[outcome]?.length)
          .map((outcome) => (
            <div key={outcome} className={common.stackTight}>
              <span className={common.hint}>{outcomeName(outcome)}</span>
              <div className={common.rowWrap}>
                {rules[outcome].map((code) => (
                  <Badge key={code} variant="outline">
                    {ruleName(code)}
                  </Badge>
                ))}
              </div>
            </div>
          ))}
      </CardContent>
    </Card>
  );
}

function Terms({ data }: { data: MatchDetail }) {
  const terms = data.terms;
  if (!terms) return null;
  const deliverables = terms.deliverables.length
    ? terms.deliverables.map((d) => `${d.count} × ${deliverableLabel(d.content_type as Deliverable)}`)
    : terms.content_types.map((t) => deliverableLabel(t as Deliverable));
  const clashes = data.review_reasons.filter((r) => r.rule === "EXCLUSIVITY" || r.rule === "WORKLOAD");
  return (
    <Card>
      <CardHeader>
        <CardTitle>{trans("matching.match.terms")}</CardTitle>
      </CardHeader>
      <CardContent className={common.stackTight}>
        {terms.collaboration_model && (
          <p>{trans("matching.match.deal", { model: modelName(terms.collaboration_model) })}</p>
        )}
        {deliverables.length > 0 && (
          <p>{trans("matching.match.deliverables", { list: deliverables.join(", ") })}</p>
        )}
        {terms.starts_on && terms.ends_on && (
          <p>{trans("matching.match.dates", { from: terms.starts_on, to: terms.ends_on })}</p>
        )}
        {terms.payment_terms_days != null && (
          <p>{trans("matching.match.payment", { days: terms.payment_terms_days })}</p>
        )}
        {clashes.length > 0 && (
          <div className={common.stackTight}>
            <strong>{trans("matching.match.clashes")}</strong>
            {clashes.map((c) => (
              <p key={c.rule} className={styles.clash}>
                {ruleName(c.rule)}: {c.detail}
              </p>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export { MatchPage as Component };

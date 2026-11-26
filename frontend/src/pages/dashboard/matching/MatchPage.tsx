import { BadgeCheck, TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { deliverableLabel } from "@/features/campaigns/campaignFlow";
import { InfoNotes } from "@/features/matching/InfoNotes";
import { ScoreTrio } from "@/features/matching/ScoreTrio";
import {
  featureName,
  intentName,
  modelName,
  outcomeName,
  percent,
  rupees,
  ruleName,
  score,
  sourceName,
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
  const data = match.data;
  const own = data.view === "creator";
  const components = data.components;

  return (
    <div className={styles.root}>
      <header className={common.pageHeader}>
        <p className={common.pageEyebrow}>{data.terms?.campaign_title}</p>
        <h1 className={common.pageTitle}>
          {trans(own ? "matching.match.titleCreator" : "matching.match.titleBrand")}
          {!own && data.creator_name ? `: ${data.creator_name}` : ""}
        </h1>
        <div className={common.rowWrap}>
          <Badge
            variant="outline"
            className={data.status === "eligible" ? common.badgeSuccess : common.badgeWarning}
          >
            {trans(`matching.status.${data.status}`)}
          </Badge>
          {components.gate?.state === "BELOW" && !own && (
            <Badge variant="outline">{trans("matching.unlikely")}</Badge>
          )}
          {data.verified && (
            <Badge variant="outline" className={styles.verified}>
              <BadgeCheck aria-hidden />
              {trans("matching.verified")}
            </Badge>
          )}
        </div>
      </header>

      <ScoreTrio
        brand={data.brand_side_score}
        creator={data.creator_side_score}
        overall={data.reciprocal_score}
        own={own}
      />
      {!own && <p className={common.hint}>{trans("matching.poolNote")}</p>}

      {data.review_reasons.length > 0 && (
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
      )}
      <InfoNotes notes={components.info} />

      <div className={styles.columns}>
        {!own && components.brand.length > 0 && (
          <Contributions
            title={trans("matching.match.brandSide")}
            features={components.brand}
            total={data.brand_side_score ?? 0}
          />
        )}
        <Contributions
          title={trans(own ? "matching.match.creatorSideOwn" : "matching.match.creatorSide")}
          features={components.creator}
          total={data.creator_side_score}
        />
      </div>

      {own && data.terms && <Terms data={data} />}
      <PriceBlock components={components} own={own} />
      <ContentBlock data={data} own={own} />
      <RulesBlock rules={components.rules} />

      <Card>
        <CardHeader>
          <CardTitle>{trans("matching.match.evidence")}</CardTitle>
        </CardHeader>
        <CardContent>
          <ul className={styles.evidence}>
            {data.evidence
              .filter((item) => item.kind !== "INFO")
              .map((item) => (
                <li key={item.id} className={styles.evidenceItem}>
                  <span>
                    {item.label}
                    {item.value_text ? `: ${item.value_text}` : ""}
                    {item.value_numeric != null && !item.value_text
                      ? `: ${item.value_numeric.toLocaleString("en-IN")}`
                      : ""}
                  </span>
                  <Badge variant="outline" className={item.source === "oauth" ? styles.verified : undefined}>
                    {sourceName(item.source)}
                  </Badge>
                </li>
              ))}
          </ul>
        </CardContent>
      </Card>

      {data.neighbours.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>{trans("matching.match.neighbours")}</CardTitle>
          </CardHeader>
          <CardContent className={styles.neighbours}>
            {data.neighbours.map((n) => (
              <div key={`${n.campaign_id}-${n.creator_id}`} className={common.stackTight}>
                <strong>
                  {trans("matching.match.neighbourRank", { rank: n.rank ?? "–" })} ·{" "}
                  {score(n.reciprocal_score)}
                </strong>
                <ul className={styles.deltas}>
                  {Object.entries(n.deltas)
                    .filter(([, delta]) => Math.abs(delta) >= 0.01)
                    .map(([key, delta]) => (
                      <li key={key} className={delta > 0 ? styles.deltaUp : styles.deltaDown}>
                        {featureName(key.split(".")[1])} {delta > 0 ? "+" : ""}
                        {delta.toFixed(2)}
                      </li>
                    ))}
                </ul>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {own && data.terms && data.terms.brand_page_published && (
        <Link className={common.link} to={paths.dashboard.brandPublic(data.terms.brand_id)}>
          {trans("matching.match.brandLink")}
        </Link>
      )}
      {own && data.terms && !data.terms.brand_page_published && (
        <p className={common.mutedText}>
          {data.terms.brand_name && <strong>{data.terms.brand_name}</strong>}{" "}
          {trans("matching.match.brandUnpublished")}
        </p>
      )}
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

import { BadgeCheck, RefreshCw, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { InfoNotes } from "@/features/matching/InfoNotes";
import { ScoreTrio } from "@/features/matching/ScoreTrio";
import { percent, priceLabel, ruleName } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import type {
  MatchPlatform,
  PriceBand,
  RecommendationRow,
  StatusFilter,
} from "@/services/Matching/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { ShortlistPanel } from "./ShortlistPanel";

import styles from "./CampaignRecommendationsPage.module.scss";

const PAGE = 20;
const STATUSES: StatusFilter[] = ["all", "eligible", "review"];
const BANDS: PriceBand[] = ["WITHIN_BUDGET", "ABOVE_BUDGET", "PRICE_UNKNOWN"];
const PLATFORMS: MatchPlatform[] = ["INSTAGRAM", "YOUTUBE", "BLUESKY"];
const ANY = "any";

/** E01 Recommended creators, with the E05 shortlist check. Everything shown comes from the API. */
export function CampaignRecommendationsPage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const status = (params.get("status") as StatusFilter | null) ?? "all";
  const band = (params.get("price") as PriceBand | null) ?? null;
  const platform = (params.get("platform") as MatchPlatform | null) ?? null;
  const offset = Math.max(0, Number(params.get("offset") ?? 0) || 0);
  const [selected, setSelected] = useState<string[]>([]);

  const page = useApi(matchingService.recommendations);
  const generate = useApi(matchingService.generate, {
    onSuccess: () => void page.execute(id, { status, price_band: band, platform, offset }),
  });
  const { execute } = page;
  useEffect(() => {
    void execute(id, { status, price_band: band, platform, limit: PAGE, offset });
  }, [execute, id, status, band, platform, offset]);

  const setFilter = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value && value !== ANY && value !== "all") next.set(key, value);
    else next.delete(key);
    next.delete("offset");
    setParams(next);
  };
  const toggle = (creatorId: string, on: boolean) =>
    setSelected((current) =>
      on ? [...new Set([...current, creatorId])] : current.filter((c) => c !== creatorId),
    );

  if (page.error) return <ErrorScreen error={page.error} onRetry={() => void execute(id, {})} />;
  if (!page.data) return <PageLoader />;
  const data = page.data;
  const notGenerated = data.staleness.reasons.includes("not_generated");

  return (
    <div className={styles.root}>
      <header className={common.pageHeader}>
        <p className={common.pageEyebrow}>{trans("matching.recommendations.eyebrow")}</p>
        <h1 className={common.pageTitle}>{trans("matching.recommendations.title")}</h1>
        <p className={common.pageDescription}>{trans("matching.recommendations.description")}</p>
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
            <Button
              size="sm"
              variant="outline"
              disabled={generate.isLoading}
              onClick={() => void generate.execute(id)}
            >
              {generate.isLoading ? <Spinner aria-hidden /> : <RefreshCw aria-hidden />}
              {trans("matching.refresh")}
            </Button>
          </AlertDescription>
        </Alert>
      )}
      {generate.error && <ErrorScreen error={generate.error} />}

      <div className={styles.summary}>
        <p className={common.mutedText}>
          {trans("matching.status.eligible")}: {data.totals.eligible} ·{" "}
          {trans("matching.status.review")}: {data.totals.review}
        </p>
        <Link className={common.link} to={paths.dashboard.campaignExclusions(id)}>
          {trans("matching.recommendations.excludedLink", { count: data.totals.excluded })}
        </Link>
      </div>
      <p className={common.hint}>{trans("matching.stretchNote")}</p>

      <section className={styles.filters} aria-label={trans("matching.recommendations.filters")}>
        <FilterSelect
          label={trans("matching.recommendations.statusLabel")}
          value={status}
          options={STATUSES.map((s) => [
            s,
            s === "all" ? trans("matching.recommendations.statusAll") : trans(`matching.status.${s}`),
          ])}
          onChange={(value) => setFilter("status", value)}
        />
        <FilterSelect
          label={trans("matching.recommendations.priceLabel")}
          value={band ?? ANY}
          options={[
            [ANY, trans("matching.recommendations.priceAll")],
            ...BANDS.map((b): [string, string] => [b, priceLabel({ band: b })]),
          ]}
          onChange={(value) => setFilter("price", value)}
        />
        <FilterSelect
          label={trans("matching.recommendations.platformLabel")}
          value={platform ?? ANY}
          options={[
            [ANY, trans("matching.recommendations.platformAll")],
            ...PLATFORMS.map((p): [string, string] => [p, p.charAt(0) + p.slice(1).toLowerCase()]),
          ]}
          onChange={(value) => setFilter("platform", value)}
        />
      </section>

      <div className={styles.layout}>
        <section className={styles.list} aria-busy={page.isLoading}>
          {data.items.length === 0 && <p>{trans("matching.recommendations.empty")}</p>}
          {data.items.map((row) => (
            <RecommendationCard
              key={row.creator_id}
              row={row}
              checked={selected.includes(row.creator_id)}
              onCheck={(on) => toggle(row.creator_id, on)}
            />
          ))}
          <div className={styles.pager}>
            {offset > 0 && (
              <Button
                variant="outline"
                onClick={() => setFilter("offset", String(Math.max(0, offset - PAGE)) || null)}
              >
                {trans("matching.recommendations.previous")}
              </Button>
            )}
            {data.total > 0 && (
              <span className={common.mutedText}>
                {trans("matching.recommendations.shown", {
                  from: offset + 1,
                  to: Math.min(offset + PAGE, data.total),
                  total: data.total,
                })}
              </span>
            )}
            {offset + PAGE < data.total && (
              <Button
                variant="outline"
                onClick={() => {
                  const next = new URLSearchParams(params);
                  next.set("offset", String(offset + PAGE));
                  setParams(next);
                }}
              >
                {trans("matching.recommendations.next")}
              </Button>
            )}
          </div>
        </section>
        <ShortlistPanel campaignId={id} creatorIds={selected} />
      </div>
    </div>
  );
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: [string, string][];
  onChange: (value: string) => void;
}) {
  return (
    <label className={styles.filter}>
      <span className={common.hint}>{label}</span>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger aria-label={label} className={styles.filterTrigger}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map(([key, text]) => (
            <SelectItem key={key} value={key}>
              {text}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </label>
  );
}

function RecommendationCard({
  row,
  checked,
  onCheck,
}: {
  row: RecommendationRow;
  checked: boolean;
  onCheck: (on: boolean) => void;
}) {
  const name = row.creator_name ?? row.creator_id;
  return (
    <Card>
      <CardContent className={styles.row}>
        <div className={styles.rowHead}>
          <Checkbox
            checked={checked}
            onCheckedChange={(value) => onCheck(value === true)}
            aria-label={trans("matching.recommendations.select", { name })}
          />
          <span className={styles.rank}>
            {row.rank != null && trans("matching.recommendations.rank", { rank: row.rank })}
          </span>
          <h2 className={common.sectionHeading}>{name}</h2>
          <Badge
            variant="outline"
            className={row.status === "eligible" ? common.badgeSuccess : common.badgeWarning}
          >
            {trans(`matching.status.${row.status}`)}
          </Badge>
          {row.gate.state === "BELOW" && (
            <Badge variant="outline" className={styles.unlikely}>
              {trans("matching.unlikely")}
            </Badge>
          )}
          {row.verified && (
            <Badge variant="outline" className={styles.verified}>
              <BadgeCheck aria-hidden />
              {trans("matching.verified")}
            </Badge>
          )}
        </div>
        <ScoreTrio
          brand={row.brand_side_score}
          creator={row.creator_side_score}
          overall={row.reciprocal_score}
        />
        <p
          className={mergeClassProp(
            styles.price,
            row.price.band === "PRICE_UNKNOWN" && styles.priceUnknown,
          )}
        >
          {priceLabel(row.price)}
        </p>
        {/* A row to review lists its flags; the one-line reason would only repeat the first. */}
        {row.review_reasons.length === 0 && <p className={common.mutedText}>{row.reason}</p>}
        {row.review_reasons.length > 0 && (
          <ul className={styles.flags}>
            {row.review_reasons.map((flag) => (
              <li key={`${flag.rule}-${flag.detail}`}>
                <TriangleAlert aria-hidden className={common.iconSmall} />
                <strong>{ruleName(flag.rule)}</strong>: {flag.detail}
              </li>
            ))}
          </ul>
        )}
        <InfoNotes notes={row.info} />
        <div className={styles.rowFoot}>
          <span className={common.hint}>
            {trans("matching.coverage", {
              percent: percent(((row.coverage.brand ?? 0) + (row.coverage.creator ?? 0)) / 2),
            })}
          </span>
          <Link className={common.link} to={paths.dashboard.match(row.campaign_id, row.creator_id)}>
            {trans("matching.recommendations.open")}
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}

export { CampaignRecommendationsPage as Component };

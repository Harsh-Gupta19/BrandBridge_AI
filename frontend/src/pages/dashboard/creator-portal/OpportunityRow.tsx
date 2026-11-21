import { ArrowRight, Bookmark, BookmarkCheck, RotateCcw, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import type { HideReason } from "@/features/creators/feedMarks";
import { trans } from "@/i18n";
import type { OpportunityItem } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";

import { DualScore, MatchBadge } from "../campaigns/discovery/DualScore";
import { initials } from "../campaigns/discovery/format";
import { deliverableLabel } from "../proposals/deliverables";
import styles from "./OpportunityRow.module.scss";

function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

// B11 · One campaign in the creator's feed: who and when, the match with both sides, what my
// own card charges for their ask against their cap, and the plain reason it is here. Save keeps
// it under the Saved tab; a campaign put aside with "Not for me" shows why and can be restored.
export function OpportunityRow({
  item,
  cardTotal,
  invited,
  saved,
  onToggleSaved,
  hiddenReason,
  onRestore,
}: {
  item: OpportunityItem;
  cardTotal: number | null;
  invited: boolean;
  saved: boolean;
  onToggleSaved: () => void;
  hiddenReason?: HideReason;
  onRestore: () => void;
}) {
  const c = item.campaign;
  const headroom =
    cardTotal !== null && c.max_rate_inr !== null ? c.max_rate_inr - cardTotal : null;
  return (
    <article className={styles.card}>
      <div className={styles.top}>
        <span className={styles.avatar} aria-hidden>
          {initials(c.brand_name)}
        </span>
        <div className={common.stackSmall}>
          <span className={common.rowWrap}>
            <Link to={paths.dashboard.opportunityDetail(c.id)} className={styles.title}>
              {c.title}
            </Link>
            {invited ? (
              <Badge className={common.badgeDestructive}>
                {trans("opportunities.feed.invited")}
              </Badge>
            ) : null}
            {item.eligibility_status !== "PASS" ? (
              <Badge className={common.badgeWarning}>{trans("discovery.status.review")}</Badge>
            ) : null}
            {hiddenReason ? (
              <Badge variant="secondary">
                {trans("opportunities.feed.hiddenBecause", {
                  reason: trans(`opportunityDetail.notForMe.reasons.${hiddenReason}`),
                })}
              </Badge>
            ) : null}
          </span>
          <span className={common.hint}>
            {[
              c.brand_name,
              c.starts_on || c.ends_on
                ? `${shortDate(c.starts_on)} – ${shortDate(c.ends_on)}`
                : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
          <p className={common.rowWrap}>
            {c.content_types.length ? (
              <Badge variant="outline">
                {trans("opportunities.feed.yourBundle", {
                  ask: c.content_types.map((d) => deliverableLabel(d)).join(" + "),
                  amount: cardTotal !== null ? formatCurrency(cardTotal) : "—",
                })}
              </Badge>
            ) : null}
            {c.max_rate_inr !== null ? (
              <Badge variant="outline">
                {trans("opportunities.feed.theirCap", { amount: formatCurrency(c.max_rate_inr) })}
              </Badge>
            ) : null}
            {headroom !== null && headroom > 0 ? (
              <Badge className={common.badgeSuccess}>
                {trans("opportunities.feed.headroom", { amount: formatCurrency(headroom) })}
              </Badge>
            ) : headroom !== null && headroom < 0 ? (
              <Badge className={common.badgeWarning}>
                {trans("opportunities.feed.overCap", { amount: formatCurrency(-headroom) })}
              </Badge>
            ) : null}
          </p>
        </div>
        <div className={styles.score}>
          <MatchBadge value={item.scores.reciprocal} />
          <div className={styles.sides}>
            <DualScore
              brand={item.scores.creator_side}
              creator={item.scores.brand_side}
              brandLabel={trans("opportunities.feed.forYou")}
              creatorLabel={trans("opportunities.feed.forThem")}
            />
          </div>
        </div>
      </div>
      <div className={styles.why}>
        <Sparkles className={common.iconSuccess} aria-hidden />
        <p className={styles.whyText}>
          {item.why.slice(0, 2).join(" ") || trans("opportunities.whyEmpty")}
        </p>
        <span className={styles.actions}>
          {hiddenReason ? (
            <Button type="button" variant="ghost" size="sm" onClick={onRestore}>
              <RotateCcw data-icon="inline-start" />
              {trans("opportunities.feed.restore")}
            </Button>
          ) : (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-pressed={saved}
              onClick={onToggleSaved}
            >
              {saved ? (
                <BookmarkCheck data-icon="inline-start" />
              ) : (
                <Bookmark data-icon="inline-start" />
              )}
              {trans(saved ? "opportunities.feed.saved" : "opportunities.feed.save")}
            </Button>
          )}
          <Link
            to={paths.dashboard.opportunityDetail(c.id)}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            {trans("opportunities.feed.open")}
            <ArrowRight data-icon="inline-end" />
          </Link>
        </span>
      </div>
    </article>
  );
}

import {
  Check,
  Clock,
  Eye,
  FileText,
  Film,
  Flag,
  IndianRupee,
  Info,
  Lock,
  Sparkles,
  Star,
  Target,
  TrendingUp,
  Wallet,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { proposalService } from "@/services/Proposals/proposalService";
import type { Again, CollaborationDetail } from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { compactNumber, percent } from "../campaigns/discovery/format";
import styles from "./DeliveredView.module.scss";

const AGAIN: Again[] = ["YES", "MAYBE", "NO"];

function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

// C08 · Delivered and measured: how the posts in the window did against the creator's own
// median, a private rating each side gives the other, and the payment.
export function DeliveredView({
  c,
  other,
  busy,
  onPaid,
  onUpdate,
  onShowAgreement,
  onSeed,
}: {
  c: CollaborationDetail;
  other: string;
  busy: boolean;
  /** Brand only: record that the fee was paid. */
  onPaid: () => void;
  onUpdate: (next: CollaborationDetail) => void;
  onShowAgreement: () => void;
  /** Starts a message in the thread ("Raise an issue"). */
  onSeed: (text: string) => void;
}) {
  const o = c.outcome;
  const isBrand = c.my_side === "BRAND";
  // Brand side: the campaign's own cost per 1k views, to compare this creator against.
  const campaign = useApi((signal) => proposalService.campaignResults(signal, c.campaign.id), {
    immediate: isBrand,
  });
  const [stars, setStars] = useState(o?.my_rating ?? 0);
  const [note, setNote] = useState(o?.my_note ?? "");
  const [again, setAgain] = useState<Again | null>(o?.my_again ?? null);
  const [editing, setEditing] = useState(!o?.my_rating);
  const rate = useApi(
    (signal) =>
      proposalService.rateCollaboration(signal, c.id, {
        rating: stars,
        note: note.trim() || null,
        again,
      }),
    {
      onSuccess: (next) => {
        onUpdate(next);
        setEditing(false);
      },
    },
  );

  const ratio = o?.views_per_post && o.median_views ? o.views_per_post / o.median_views : null;
  const costPer1k = c.agreed_amount && o?.views ? (c.agreed_amount / o.views) * 1000 : null;
  const match = c.context?.match ?? null;
  const top = Math.max(o?.views_per_post ?? 0, o?.median_views ?? 0, 1);
  // Posts are counted until a week after the end date; before that the numbers can still move.
  const settling = Boolean(o?.window_end && Date.now() < Date.parse(`${o.window_end}T00:00:00`));
  const pending = settling ? <Skeleton className={styles.statPending} /> : "—";
  const average = campaign.data?.cost_per_1k ?? null;

  return (
    <>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("collaborations.title"), to: paths.dashboard.collaborations },
              { label: c.campaign.title, to: paths.dashboard.collaborationsFor(c.campaign.id) },
              { label: trans("collaborations.delivered.crumb") },
            ]}
          />
          <h1 className={styles.titleLine}>
            {trans("collaborations.delivered.title")}
            <Badge className={common.badgeSuccess}>
              <Check data-icon="inline-start" />
              {trans("collaborations.delivered.complete")}
            </Badge>
          </h1>
          <p className={common.pageDescription}>
            {c.paid_at
              ? trans("collaborations.delivered.subtitlePaid", { date: shortDate(c.paid_at) })
              : trans("collaborations.delivered.subtitleDue", {
                  days: c.context?.payment_terms_days ?? 14,
                })}
          </p>
        </div>
        <div className={common.rowWrap}>
          {isBrand ? (
            <Link
              to={paths.dashboard.campaignResults(c.campaign.id)}
              className={buttonVariants({ variant: "ghost" })}
            >
              <Target data-icon="inline-start" />
              {trans("collaborations.delivered.campaignResults")}
            </Link>
          ) : (
            <Link
              to={paths.dashboard.opportunities}
              className={buttonVariants({ variant: "ghost" })}
            >
              <Sparkles data-icon="inline-start" />
              {trans("collaborations.delivered.opportunities")}
            </Link>
          )}
          <Button type="button" variant="outline" onClick={onShowAgreement}>
            <FileText data-icon="inline-start" />
            {trans("collaborations.workspace.viewAgreement")}
          </Button>
        </div>
      </header>

      <h2 className={styles.sectionTitle}>
        {trans("collaborations.delivered.performed")}
        {settling ? (
          <Badge variant="outline">
            <Clock data-icon="inline-start" />
            {trans("collaborations.delivered.provisional", {
              date: shortDate(o?.window_end ?? null),
            })}
          </Badge>
        ) : null}
      </h2>
      <div className={styles.stats}>
        <Stat
          icon={<Film className={common.iconMuted} aria-hidden />}
          label={trans("collaborations.delivered.posts")}
          value={String(o?.posts ?? 0)}
          note={
            o?.window_start
              ? trans("collaborations.delivered.window", {
                  from: shortDate(o.window_start),
                  to: shortDate(o.window_end),
                })
              : ""
          }
        />
        <Stat
          icon={<Eye className={common.iconMuted} aria-hidden />}
          label={trans("collaborations.delivered.views")}
          value={o?.views != null ? compactNumber(o.views) : pending}
          note={
            o?.views != null
              ? ""
              : trans(
                  o?.posts
                    ? "collaborations.delivered.noViews"
                    : "collaborations.delivered.noPostsYet",
                )
          }
        />
        <Stat
          icon={<TrendingUp className={common.iconMuted} aria-hidden />}
          label={trans("collaborations.delivered.perPost")}
          value={o?.views_per_post != null ? compactNumber(Math.round(o.views_per_post)) : pending}
          note={
            o?.median_views != null
              ? trans("collaborations.delivered.vsMedian", {
                  median: compactNumber(Math.round(o.median_views)),
                })
              : ""
          }
          good={ratio !== null && ratio >= 1}
        />
        <Stat
          icon={<IndianRupee className={common.iconMuted} aria-hidden />}
          label={trans("collaborations.delivered.cost1k")}
          value={costPer1k !== null ? formatCurrency(Math.round(costPer1k)) : pending}
          note={[
            costPer1k !== null && c.agreed_amount !== null && o?.views
              ? trans("collaborations.delivered.costNote", {
                  amount: formatCurrency(c.agreed_amount),
                  views: compactNumber(o.views),
                })
              : null,
            isBrand && average !== null
              ? trans("collaborations.delivered.campaignAverage", {
                  amount: formatCurrency(Math.round(average)),
                })
              : null,
          ]
            .filter(Boolean)
            .join(" · ")}
          good={costPer1k !== null && average !== null && costPer1k <= average}
        />
      </div>

      {ratio !== null && ratio >= 1 ? (
        <Alert className={styles.goodAlert}>
          <TrendingUp />
          <AlertTitle>
            {trans(
              isBrand
                ? "collaborations.delivered.beatTheirs"
                : "collaborations.delivered.beatYours",
              {
                x: ratio.toFixed(1),
              },
            )}
          </AlertTitle>
          <AlertDescription>{trans("collaborations.delivered.beatBody")}</AlertDescription>
        </Alert>
      ) : settling ? (
        <Alert>
          <Clock />
          <AlertTitle>{trans("collaborations.delivered.settlingTitle")}</AlertTitle>
          <AlertDescription>
            {trans("collaborations.delivered.settlingBody", {
              date: shortDate(o?.window_end ?? null),
            })}
          </AlertDescription>
        </Alert>
      ) : o && o.posts === 0 ? (
        <Alert>
          <Info />
          <AlertDescription>{trans("collaborations.delivered.noPosts")}</AlertDescription>
        </Alert>
      ) : null}

      <div className={styles.columns}>
        <div className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("collaborations.delivered.rateTitle")}
              </CardTitle>
              <CardDescription>{trans("collaborations.delivered.rateBody")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stack}>
              {editing ? (
                <form
                  className={common.stack}
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (stars) void rate.execute();
                  }}
                >
                  <div className={common.stackSmall}>
                    <span className={styles.question}>
                      {trans("collaborations.delivered.howWas", { name: other })}
                    </span>
                    <span
                      className={styles.stars}
                      role="radiogroup"
                      aria-label={trans("collaborations.delivered.howWas", { name: other })}
                    >
                      {[1, 2, 3, 4, 5].map((n) => (
                        <button
                          key={n}
                          type="button"
                          role="radio"
                          aria-checked={stars === n}
                          aria-label={trans("collaborations.delivered.starLabel", { n })}
                          className={mergeClassProp(styles.star, n <= stars && styles.starOn)}
                          onClick={() => setStars(n)}
                        >
                          <Star aria-hidden />
                        </button>
                      ))}
                      {stars ? (
                        <span className={common.hint}>
                          {trans("collaborations.delivered.ofFive", { n: stars })}
                        </span>
                      ) : null}
                    </span>
                  </div>
                  <label className={common.stackSmall}>
                    <span className={styles.question}>
                      {trans("collaborations.delivered.whatWent")}{" "}
                      <span className={common.hint}>
                        {trans("collaborations.delivered.optional")}
                      </span>
                    </span>
                    <Textarea
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      maxLength={1000}
                      rows={3}
                    />
                  </label>
                  <div className={common.stackSmall}>
                    <span className={styles.question}>
                      {trans("collaborations.delivered.again")}
                    </span>
                    <span className={common.rowWrap}>
                      {AGAIN.map((a) => (
                        <Button
                          key={a}
                          type="button"
                          size="sm"
                          variant={again === a ? "default" : "outline"}
                          aria-pressed={again === a}
                          onClick={() => setAgain(again === a ? null : a)}
                        >
                          {again === a ? <Check data-icon="inline-start" /> : null}
                          {trans(`collaborations.delivered.againOptions.${a}`)}
                        </Button>
                      ))}
                    </span>
                  </div>
                  {rate.error ? (
                    <Alert variant="destructive">
                      <AlertDescription>{rate.error.message}</AlertDescription>
                    </Alert>
                  ) : null}
                  <div className={styles.rateFooter}>
                    <span className={mergeClassProp(common.hint, common.row)}>
                      <Lock className={common.iconSmall} aria-hidden />
                      {trans("collaborations.delivered.private", { name: other })}
                    </span>
                    <Button type="submit" disabled={!stars || rate.isLoading}>
                      {rate.isLoading ? <Spinner data-icon="inline-start" /> : null}
                      {trans("collaborations.delivered.submit")}
                    </Button>
                  </div>
                </form>
              ) : (
                <div className={common.stackSmall}>
                  <p className={common.row}>
                    <Check
                      className={mergeClassProp(common.iconSmall, common.iconSuccess)}
                      aria-hidden
                    />
                    {trans("collaborations.delivered.thanks", { n: o?.my_rating ?? stars })}
                  </p>
                  <Button type="button" variant="ghost" size="sm" onClick={() => setEditing(true)}>
                    {trans("collaborations.delivered.edit")}
                  </Button>
                </div>
              )}
              {o?.other_rated ? (
                <p className={common.hint}>
                  {trans("collaborations.delivered.otherRated", { name: other })}
                </p>
              ) : null}
            </CardContent>
          </Card>
          <Alert>
            <Info />
            <AlertTitle>{trans("collaborations.delivered.declinedTitle")}</AlertTitle>
            <AlertDescription>{trans("collaborations.delivered.declinedBody")}</AlertDescription>
          </Alert>
        </div>

        <aside className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Target className={common.iconMuted} aria-hidden />
                {trans("collaborations.delivered.expectedTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              {match ? (
                <div className={styles.matchRow}>
                  <span className={common.textColumn}>
                    <span className={common.hint}>
                      {trans("collaborations.delivered.onList", { name: c.brand.name })}
                    </span>
                    <span className={styles.bigNumber}>
                      {match.rank ? `#${match.rank}` : "—"}
                      <span className={common.hint}> / {match.ranked}</span>
                    </span>
                  </span>
                  <span className={common.textColumn}>
                    <span className={common.hint}>{trans("collaborations.delivered.match")}</span>
                    <span className={styles.bigNumber}>{percent(match.reciprocal)}</span>
                  </span>
                </div>
              ) : null}
              <div className={common.stackSmall}>
                <span className={common.rowBetween}>
                  <span className={common.hint}>{trans("collaborations.delivered.expected")}</span>
                  <span className={common.numeric}>
                    {o?.median_views != null ? compactNumber(Math.round(o.median_views)) : "—"}
                  </span>
                </span>
                <Progress
                  value={((o?.median_views ?? 0) / top) * 100}
                  className={styles.barMuted}
                />
                <span className={common.rowBetween}>
                  <span className={common.hint}>{trans("collaborations.delivered.actual")}</span>
                  <span className={common.numeric}>
                    {o?.views_per_post != null ? compactNumber(Math.round(o.views_per_post)) : "—"}
                  </span>
                </span>
                <Progress value={((o?.views_per_post ?? 0) / top) * 100} />
              </div>
              <p className={common.hint}>{trans("collaborations.delivered.oneResult")}</p>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("collaborations.delivered.payment")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <div className={styles.payment}>
                <span className={common.textColumn}>
                  <strong>
                    {trans("collaborations.delivered.from", {
                      amount:
                        c.agreed_amount !== null
                          ? formatCurrency(c.agreed_amount, c.currency)
                          : "—",
                      name: c.brand.name,
                    })}
                  </strong>
                  <span className={common.hint}>
                    {c.paid_at
                      ? trans("collaborations.workspace.paidOn", { date: shortDate(c.paid_at) })
                      : trans("collaborations.delivered.dueAfter", {
                          days: c.context?.payment_terms_days ?? 14,
                        })}
                  </span>
                </span>
                <Badge className={c.paid_at ? common.badgeSuccess : common.badgeWarning}>
                  {c.paid_at ? (
                    <Check data-icon="inline-start" />
                  ) : (
                    <Clock data-icon="inline-start" />
                  )}
                  {c.paid_at
                    ? trans("collaborations.delivered.paid")
                    : trans("collaborations.delivered.pending")}
                </Badge>
              </div>
              {c.paid_at ? null : (
                <>
                  <p className={common.hint}>
                    {trans(
                      isBrand
                        ? "collaborations.delivered.payNoteBrand"
                        : "collaborations.delivered.payNoteCreator",
                      { name: other },
                    )}
                  </p>
                  {isBrand && c.permissions.can_mark_paid ? (
                    <Button type="button" onClick={onPaid} disabled={busy}>
                      {busy ? (
                        <Spinner data-icon="inline-start" />
                      ) : (
                        <Wallet data-icon="inline-start" />
                      )}
                      {trans("collaborations.workspace.markPaid")}
                    </Button>
                  ) : (
                    <Button
                      type="button"
                      variant="ghost"
                      className={styles.issueAction}
                      onClick={() => onSeed(trans("collaborations.delivered.paymentSeed"))}
                    >
                      <Flag data-icon="inline-start" />
                      {trans("collaborations.workspace.raiseIssue")}
                    </Button>
                  )}
                </>
              )}
            </CardContent>
          </Card>
        </aside>
      </div>
    </>
  );
}

function Stat({
  icon,
  label,
  value,
  note,
  good,
}: {
  icon: React.ReactNode;
  label: string;
  value: React.ReactNode;
  note: string;
  good?: boolean;
}) {
  return (
    <div className={styles.stat}>
      <span className={mergeClassProp(common.row, common.hint)}>
        {icon}
        {label}
      </span>
      <span className={styles.statValue}>{value}</span>
      {note ? (
        <span className={mergeClassProp(common.hint, good && styles.good)}>{note}</span>
      ) : null}
    </div>
  );
}

import {
  ArrowRight,
  Bell,
  CalendarClock,
  Check,
  Clapperboard,
  Download,
  Eye,
  FileSignature,
  Handshake,
  Radio,
  Target,
  TrendingUp,
  Wallet,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Progress } from "@/components/ui/progress";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { useAuthStore } from "@/features/auth/authStore";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { proposalService } from "@/services/Proposals/proposalService";
import type { CollaborationSummary } from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { downloadCsv } from "@/utils/downloadCsv";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { plural } from "@/utils/plural";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { compactNumber, initials } from "../campaigns/discovery/format";
import { describeDeliverables } from "../proposals/deliverables";
import styles from "./CollaborationsPage.module.scss";

type Column = "agreement" | "production" | "review" | "live";
const COLUMNS: { key: Column; icon: typeof FileSignature }[] = [
  { key: "agreement", icon: FileSignature },
  { key: "production", icon: Clapperboard },
  { key: "review", icon: Eye },
  { key: "live", icon: Radio },
];
const ALL = "all";
const CAMPAIGN_PARAM = "campaign_id";
const DAY = 86_400_000;

type CardAction = { kind: "approve" | "remind"; id: string };

// Which board column a collaboration sits in: until the agreement is approved by both it waits
// on the agreement; then production, review, and live once completed.
function columnOf(c: CollaborationSummary): Column | null {
  if (c.status === "CANCELLED") return null;
  if (c.status === "COMPLETED") return "live";
  if (c.status === "IN_REVIEW") return "review";
  if (c.agreement_status !== "APPROVED") return "agreement";
  return "production";
}

function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

/** Whole days from today to the date; negative once it has passed. */
function daysUntil(iso: string | null): number | null {
  if (!iso) return null;
  const day = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((day.getTime() - today.getTime()) / DAY);
}

/** How many pieces the collaboration asks for ("1 Reel + 2 Stories" is 3). */
function pieces(c: CollaborationSummary) {
  return (c.deliverables ?? []).reduce((sum, d) => sum + (d.quantity || 1), 0);
}

// E07 · Collaborations board: one column per stage, the dates that matter and the spend.
// A brand picks a campaign (kept in the URL as ?campaign_id=); a creator sees every
// collaboration they are in.
export function CollaborationsPage() {
  const role = useAuthStore((state) => state.activeRole);
  const isBrand = role === "BRAND";
  const [params, setParams] = useSearchParams();
  const campaignId = params.get(CAMPAIGN_PARAM) ?? ALL;
  const [reminded, setReminded] = useState<string[]>([]);
  const board = useApi((signal) => proposalService.board(signal), { immediate: true });
  const campaigns = useApi((signal) => campaignService.listMine(signal), { immediate: isBrand });
  const act = useApi(
    (signal, action: CardAction) =>
      action.kind === "approve"
        ? proposalService.updateCollaboration(signal, action.id, { status: "COMPLETED" })
        : proposalService.collaborationMessage(
            signal,
            action.id,
            trans("collaborations.board.remindMessage"),
          ),
    {
      onSuccess: (next) => {
        if (next.status !== "COMPLETED") setReminded((ids) => [...ids, next.id]);
        void board.execute();
      },
    },
  );
  const [acting, setActing] = useState<string>();
  const run = (action: CardAction) => {
    setActing(action.id);
    void act.execute(action).finally(() => setActing(undefined));
  };

  const mine = useMemo(() => {
    const all = Object.values(board.data?.columns ?? {}).flat();
    return all.filter(
      (c) =>
        c.my_side === (isBrand ? "BRAND" : "CREATOR") &&
        (campaignId === ALL || c.campaign.id === campaignId),
    );
  }, [board.data, isBrand, campaignId]);

  const byColumn = useMemo(() => {
    const out: Record<Column, CollaborationSummary[]> = {
      agreement: [],
      production: [],
      review: [],
      live: [],
    };
    for (const c of mine) {
      const col = columnOf(c);
      if (col) out[col].push(c);
    }
    return out;
  }, [mine]);

  if (board.error) return <ErrorScreen error={board.error} onRetry={() => void board.execute()} />;
  if (!board.data) return <PageLoader />;

  const live = mine.filter((c) => c.status !== "CANCELLED");
  const cancelled = mine.length - live.length;
  const committed = live.reduce((sum, c) => sum + (c.agreed_amount ?? 0), 0);
  const paid = live.filter((c) => c.paid_at).reduce((sum, c) => sum + (c.agreed_amount ?? 0), 0);
  const unpaid = live.filter((c) => c.status === "COMPLETED" && !c.paid_at);
  const campaign = (campaigns.data ?? []).find((c) => c.id === campaignId);
  // The brand's list has the dates and the budget; a creator only knows the title on the card.
  const campaignTitle = campaignId === ALL ? null : (campaign?.title ?? mine[0]?.campaign.title);
  const budget = campaign?.budget_max ?? null;
  const other = (c: CollaborationSummary) => (isBrand ? c.creator.name : c.brand.name);
  const today = new Date();
  const deliverableCount = live.reduce((sum, c) => sum + pieces(c), 0);
  const closesIn = daysUntil(campaign?.ends_on ?? null);
  const average = live.length ? committed / live.length : 0;
  const room = budget && average ? Math.floor(Math.max(0, budget - committed) / average) : null;
  const you = trans("proposals.you");

  const dates = live
    .filter((c) => c.status !== "COMPLETED")
    .flatMap((c) => {
      const rows: {
        when: string | null;
        label?: string;
        what: string;
        who: string;
        slips: string;
      }[] = [];
      if (columnOf(c) === "agreement") {
        const mineSigned = isBrand ? c.brand_approved_at : c.creator_approved_at;
        const waitingOnMe = c.agreement_version != null && !mineSigned;
        rows.push({
          when: c.created_at,
          label: trans("collaborations.board.dates.since", { date: shortDate(c.created_at) }),
          what: waitingOnMe
            ? trans("collaborations.board.dates.signMine")
            : trans("collaborations.board.dates.sign", { name: other(c) }),
          who: waitingOnMe ? you : other(c),
          slips: trans("collaborations.board.dates.signSlips"),
        });
      }
      if (c.ends_on)
        rows.push({
          when: c.ends_on,
          what: trans(
            c.status === "IN_REVIEW"
              ? isBrand
                ? "collaborations.board.dates.review"
                : "collaborations.board.dates.reviewTheirs"
              : isBrand
                ? "collaborations.board.dates.due"
                : "collaborations.board.dates.dueMine",
            { name: other(c) },
          ),
          who: (c.status === "IN_REVIEW") === isBrand ? you : other(c),
          slips: trans("collaborations.board.dates.dueSlips"),
        });
      return rows;
    })
    .concat(
      campaign?.ends_on
        ? [
            {
              when: campaign.ends_on,
              what: trans("collaborations.board.dates.closes"),
              who: trans("collaborations.board.dates.everyone"),
              slips: trans("collaborations.board.dates.closesSlips"),
            },
          ]
        : [],
    )
    .sort((a, b) => Date.parse(a.when ?? "") - Date.parse(b.when ?? ""));

  const exportCsv = () =>
    downloadCsv(
      `collaborations${campaignId === ALL ? "" : `-${campaignId}`}.csv`,
      [
        "campaign",
        "counterpart",
        "stage",
        "agreement",
        "amount",
        "deliverables",
        "starts_on",
        "ends_on",
        "paid_at",
      ],
      mine.map((c) => [
        c.campaign.title,
        other(c),
        c.status,
        c.agreement_status,
        c.agreed_amount,
        describeDeliverables(c.deliverables ?? []),
        c.starts_on,
        c.ends_on,
        c.paid_at,
      ]),
    );

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          {campaignTitle ? (
            <Breadcrumb
              items={[
                { label: trans("collaborations.title"), to: paths.dashboard.collaborations },
                { label: campaignTitle },
              ]}
            />
          ) : null}
          <h1 className={styles.titleLine}>
            {campaignTitle
              ? trans("collaborations.board.titleFor", { campaign: campaignTitle })
              : trans("collaborations.title")}
            <Badge variant="outline">
              {trans("collaborations.board.asOf", {
                date: today.toLocaleDateString(undefined, {
                  weekday: "short",
                  day: "numeric",
                  month: "short",
                }),
              })}
            </Badge>
          </h1>
          <p className={common.pageDescription}>
            {[
              plural(
                new Set(live.map((c) => (isBrand ? c.creator.id : c.brand.id))).size,
                isBrand ? "collaborations.board.creatorsOne" : "collaborations.board.brandsOne",
                isBrand ? "collaborations.board.creators" : "collaborations.board.brands",
              ),
              deliverableCount
                ? plural(
                    deliverableCount,
                    "collaborations.board.deliverablesOne",
                    "collaborations.board.deliverables",
                  )
                : null,
              trans(isBrand ? "collaborations.board.committed" : "collaborations.board.agreed", {
                amount: formatCurrency(committed),
              }),
              campaign?.ends_on
                ? closesIn !== null && closesIn >= 0
                  ? plural(
                      closesIn,
                      "collaborations.board.closesInOne",
                      "collaborations.board.closesIn",
                      { date: shortDate(campaign.ends_on) },
                    )
                  : trans("collaborations.board.closed", { date: shortDate(campaign.ends_on) })
                : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <div className={common.rowWrap}>
          {isBrand ? (
            <Select
              value={campaignId}
              onValueChange={(next) =>
                setParams(next === ALL ? {} : { [CAMPAIGN_PARAM]: next }, { replace: true })
              }
            >
              <SelectTrigger
                className={styles.campaignSelect}
                aria-label={trans("collaborations.board.campaign")}
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>{trans("collaborations.board.allCampaigns")}</SelectItem>
                {(campaigns.data ?? []).map((c) => (
                  <SelectItem key={c.id} value={c.id}>
                    {c.title}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : null}
          <Button type="button" variant="outline" onClick={exportCsv} disabled={!mine.length}>
            <Download data-icon="inline-start" />
            {trans("collaborations.board.export")}
          </Button>
          {isBrand && campaignId !== ALL ? (
            <>
              <Link
                to={paths.dashboard.campaignResults(campaignId)}
                className={buttonVariants({ variant: "outline" })}
              >
                <Target data-icon="inline-start" />
                {trans("collaborations.board.results")}
              </Link>
              <Link
                to={paths.dashboard.campaignDetail(campaignId)}
                className={buttonVariants({ variant: "secondary" })}
              >
                {trans("collaborations.board.openCampaign")}
                <ArrowRight data-icon="inline-end" />
              </Link>
            </>
          ) : null}
        </div>
      </header>

      {act.error ? (
        <Alert variant="destructive">
          <AlertDescription>{act.error.message}</AlertDescription>
        </Alert>
      ) : null}

      {mine.length === 0 ? (
        <Empty className={styles.emptyBoard}>
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <Handshake aria-hidden />
            </EmptyMedia>
            <EmptyTitle>
              {trans(
                campaignId === ALL
                  ? "collaborations.board.emptyTitle"
                  : "collaborations.board.emptyCampaignTitle",
              )}
            </EmptyTitle>
            <EmptyDescription>
              {trans(
                isBrand ? "collaborations.board.emptyBrand" : "collaborations.board.emptyCreator",
              )}
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <span className={common.rowWrap}>
              <Link to={paths.dashboard.proposals} className={buttonVariants()}>
                {trans("collaborations.board.toProposals")}
              </Link>
              <Link
                to={isBrand ? paths.dashboard.campaigns : paths.dashboard.opportunities}
                className={buttonVariants({ variant: "outline" })}
              >
                {trans(
                  isBrand
                    ? "collaborations.board.toCampaigns"
                    : "collaborations.board.toOpportunities",
                )}
              </Link>
            </span>
          </EmptyContent>
        </Empty>
      ) : (
        <>
          <div className={styles.board}>
            {COLUMNS.map(({ key, icon: Icon }) => (
              <div key={key} className={styles.column}>
                <p className={styles.columnHead}>
                  <Icon className={common.iconSmall} aria-hidden />
                  {trans(
                    `collaborations.board.columns.${key === "review" ? (isBrand ? "reviewBrand" : "reviewCreator") : key}`,
                  )}
                  <Badge variant="outline">{byColumn[key].length}</Badge>
                </p>
                {byColumn[key].length ? (
                  byColumn[key].map((c) => (
                    <BoardCard
                      key={c.id}
                      c={c}
                      column={key}
                      name={other(c)}
                      isBrand={isBrand}
                      showCampaign={campaignId === ALL}
                      busy={acting === c.id}
                      reminded={reminded.includes(c.id)}
                      onAction={run}
                    />
                  ))
                ) : (
                  <p className={styles.emptyColumn}>{trans("collaborations.board.emptyColumn")}</p>
                )}
              </div>
            ))}
          </div>
          {cancelled ? (
            <p className={common.hint}>
              {plural(
                cancelled,
                "collaborations.board.cancelledOne",
                "collaborations.board.cancelled",
              )}
            </p>
          ) : null}

          <div className={mergeClassProp(styles.below, !isBrand && styles.belowSingle)}>
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitleWithIcon}>
                  <CalendarClock className={common.iconMuted} aria-hidden />
                  {trans("collaborations.board.dates.title")}
                </CardTitle>
              </CardHeader>
              <CardContent>
                {dates.length ? (
                  <div className={styles.dates} role="table">
                    <div className={mergeClassProp(styles.dateRow, styles.dateHead)} role="row">
                      <span role="columnheader">{trans("collaborations.board.dates.when")}</span>
                      <span role="columnheader">{trans("collaborations.board.dates.what")}</span>
                      <span role="columnheader">{trans("collaborations.board.dates.who")}</span>
                      <span role="columnheader">{trans("collaborations.board.dates.slips")}</span>
                    </div>
                    {dates.map((d, i) => {
                      const late = !d.label && (daysUntil(d.when) ?? 0) < 0;
                      return (
                        <div key={`${d.what}-${i}`} className={styles.dateRow} role="row">
                          <span
                            role="cell"
                            className={mergeClassProp(
                              styles.dateWhen,
                              late && styles.dateOverdue,
                              d.label && styles.dateSince,
                            )}
                          >
                            {d.label ?? shortDate(d.when)}
                            {late ? ` · ${trans("collaborations.board.dates.overdue")}` : ""}
                          </span>
                          <span role="cell">{d.what}</span>
                          <span role="cell">
                            {d.who === you ? (
                              <Badge className={common.badgeDestructive}>{d.who}</Badge>
                            ) : (
                              d.who
                            )}
                          </span>
                          <span role="cell" className={common.hint}>
                            {d.slips}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className={common.hint}>{trans("collaborations.board.dates.none")}</p>
                )}
              </CardContent>
            </Card>

            {isBrand ? (
              <Card className={common.cardRoomy}>
                <CardHeader>
                  <CardTitle className={common.cardTitleWithIcon}>
                    <Wallet className={common.iconMuted} aria-hidden />
                    {trans("collaborations.board.spend.title")}
                  </CardTitle>
                </CardHeader>
                <CardContent className={common.stackSmall}>
                  {budget ? (
                    <>
                      <div className={common.rowBetween}>
                        <span className={styles.bigNumber}>
                          {Math.round((committed / budget) * 100)} %
                        </span>
                        <span className={common.hint}>
                          {trans("collaborations.board.spend.committed")}
                        </span>
                      </div>
                      <Progress value={Math.min(100, (committed / budget) * 100)} />
                      <p className={common.hint}>
                        {trans("collaborations.board.spend.ofBudget", {
                          committed: formatCurrency(committed),
                          budget: formatCurrency(budget),
                        })}
                        {room ? ` ${trans("collaborations.board.spend.room", { n: room })}` : ""}
                      </p>
                    </>
                  ) : (
                    <p className={common.hint}>
                      {trans("collaborations.board.spend.pickCampaign")}
                    </p>
                  )}
                  <dl className={styles.spendRows}>
                    <div className={common.rowBetween}>
                      <dt className={common.mutedText}>
                        {trans("collaborations.board.spend.committedRow")}
                      </dt>
                      <dd className={common.numeric}>{formatCurrency(committed)}</dd>
                    </div>
                    <div className={common.rowBetween}>
                      <dt className={common.mutedText}>
                        {trans("collaborations.board.spend.paid")}
                      </dt>
                      <dd className={common.numeric}>{formatCurrency(paid)}</dd>
                    </div>
                    {unpaid.map((c) => (
                      <div key={c.id} className={common.rowBetween}>
                        <dt>
                          <Link
                            to={paths.dashboard.collaborationDetail(c.id)}
                            className={common.link}
                          >
                            {trans("collaborations.board.spend.due", { name: other(c) })}
                          </Link>
                        </dt>
                        <dd className={common.numeric}>
                          {c.agreed_amount !== null ? formatCurrency(c.agreed_amount) : "—"}
                        </dd>
                      </div>
                    ))}
                    <div className={common.rowBetween}>
                      <dt className={common.mutedText}>
                        {trans("collaborations.board.spend.toPay")}
                      </dt>
                      <dd className={common.numeric}>{formatCurrency(committed - paid)}</dd>
                    </div>
                  </dl>
                  <p className={common.hint}>{trans("collaborations.board.spend.note")}</p>
                </CardContent>
              </Card>
            ) : null}
          </div>
        </>
      )}
    </section>
  );
}

function BoardCard({
  c,
  column,
  name,
  isBrand,
  showCampaign,
  busy,
  reminded,
  onAction,
}: {
  c: CollaborationSummary;
  column: Column;
  name: string;
  isBrand: boolean;
  /** On the "all campaigns" board the card says which campaign it belongs to. */
  showCampaign: boolean;
  busy: boolean;
  reminded: boolean;
  onAction: (action: CardAction) => void;
}) {
  const detail = paths.dashboard.collaborationDetail(c.id);
  const total = pieces(c);
  const late = c.status !== "COMPLETED" && (daysUntil(c.ends_on) ?? 0) < 0;
  const mineSigned = Boolean(isBrand ? c.brand_approved_at : c.creator_approved_at);
  const theirsSigned = Boolean(isBrand ? c.creator_approved_at : c.brand_approved_at);
  const drafted = c.agreement_version != null || c.agreement_status !== null;
  // Older API responses carry only the agreement's status, not who approved.
  const signaturesKnown = c.agreement_version != null;
  const ratio = c.views_per_post && c.median_views ? c.views_per_post / c.median_views : null;

  return (
    <div
      className={mergeClassProp(
        styles.card,
        column === "review" && isBrand && styles.cardAttention,
      )}
    >
      <Link to={detail} className={styles.cardHead}>
        <span className={styles.avatar} aria-hidden>
          {initials(name)}
        </span>
        <span className={common.textColumn}>
          <strong>{name}</strong>
          <span className={common.hint}>
            {showCampaign ? `${c.campaign.title} · ` : ""}
            {column === "agreement" && c.agreement_version != null ? (
              trans("collaborations.board.agreementVersion", { n: c.agreement_version })
            ) : c.ends_on ? (
              <span className={late ? styles.overdue : undefined}>
                {trans(late ? "collaborations.board.overdue" : "collaborations.board.due", {
                  date: shortDate(c.ends_on),
                })}
              </span>
            ) : null}
          </span>
        </span>
        <span className={styles.amount}>
          {c.agreed_amount !== null ? formatCurrency(c.agreed_amount, c.currency) : "—"}
        </span>
      </Link>

      {column === "agreement" ? (
        <>
          <span className={common.rowWrap}>
            {!drafted ? (
              <Badge variant="outline">{trans("collaborations.board.noAgreement")}</Badge>
            ) : signaturesKnown ? (
              <>
                <Badge className={mineSigned ? common.badgeSuccess : common.badgeWarning}>
                  {mineSigned ? <Check data-icon="inline-start" /> : null}
                  {trans(
                    mineSigned
                      ? "collaborations.board.youSigned"
                      : "collaborations.board.youNotSigned",
                  )}
                </Badge>
                <Badge variant="outline" className={theirsSigned ? common.badgeSuccess : undefined}>
                  {theirsSigned ? <Check data-icon="inline-start" /> : null}
                  {trans(
                    theirsSigned
                      ? "collaborations.board.theySigned"
                      : "collaborations.board.theyNotSigned",
                    { name },
                  )}
                </Badge>
              </>
            ) : (
              <Badge variant="outline">
                {trans(`collaborations.agreementStatus.${c.agreement_status}` as never)}
              </Badge>
            )}
          </span>
        </>
      ) : null}

      {column === "agreement" || column === "production" ? (
        <span className={styles.stageLine}>
          <span className={common.rowBetween}>
            <span className={common.hint}>
              {total
                ? describeDeliverables(c.deliverables ?? [])
                : trans("collaborations.board.deliverablesLabel")}
            </span>
            {total ? <span className={styles.count}>0/{total}</span> : null}
          </span>
          <Progress value={0} className={styles.stageBar} />
        </span>
      ) : null}

      {column === "agreement" && drafted ? (
        !signaturesKnown || !mineSigned ? (
          <Link to={detail} className={buttonVariants({ variant: "outline", size: "sm" })}>
            <FileSignature data-icon="inline-start" />
            {trans("collaborations.board.reviewAgreement")}
          </Link>
        ) : !theirsSigned ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy || reminded}
            onClick={() => onAction({ kind: "remind", id: c.id })}
          >
            {busy ? <Spinner data-icon="inline-start" /> : <Bell data-icon="inline-start" />}
            {trans(reminded ? "collaborations.board.reminded" : "collaborations.board.remind")}
          </Button>
        ) : null
      ) : null}
      {column === "agreement" && !drafted ? (
        <Link to={detail} className={buttonVariants({ variant: "outline", size: "sm" })}>
          <FileSignature data-icon="inline-start" />
          {trans("collaborations.board.draftAgreement")}
        </Link>
      ) : null}

      {column === "review" ? (
        <>
          <span className={styles.reviewNote}>
            {total ? `${describeDeliverables(c.deliverables ?? [])} · ` : ""}
            {trans(
              isBrand ? "collaborations.board.reviewBrand" : "collaborations.board.reviewCreator",
            )}
          </span>
          {isBrand ? (
            <span className={styles.cardActions}>
              <Button
                type="button"
                size="sm"
                disabled={busy}
                onClick={() => onAction({ kind: "approve", id: c.id })}
              >
                {busy ? <Spinner data-icon="inline-start" /> : <Check data-icon="inline-start" />}
                {trans("collaborations.board.approve")}
              </Button>
              <Link to={detail} className={buttonVariants({ variant: "outline", size: "sm" })}>
                {trans("collaborations.board.changes")}
              </Link>
            </span>
          ) : null}
        </>
      ) : null}

      {column === "live" ? (
        <>
          <span className={styles.metrics}>
            <span className={styles.metric}>
              <strong className={styles.metricValue}>
                {c.views != null ? compactNumber(c.views) : "—"}
              </strong>
              <span className={common.hint}>{trans("collaborations.board.views")}</span>
            </span>
            <span className={styles.metric}>
              <strong className={styles.metricValue}>
                {c.views_per_post != null ? compactNumber(Math.round(c.views_per_post)) : "—"}
              </strong>
              <span className={common.hint}>{trans("collaborations.board.perPost")}</span>
            </span>
          </span>
          {ratio !== null ? (
            <span className={mergeClassProp(styles.ratio, ratio < 1 && styles.ratioBelow)}>
              <TrendingUp className={common.iconSmall} aria-hidden />
              {trans("collaborations.board.median", { x: ratio.toFixed(1) })}
            </span>
          ) : c.views == null ? (
            <span className={common.hint}>{trans("collaborations.board.noViews")}</span>
          ) : null}
          <Badge className={c.paid_at ? common.badgeSuccess : common.badgeWarning}>
            {c.paid_at
              ? trans("collaborations.board.paidOn", { date: shortDate(c.paid_at) })
              : trans("collaborations.board.awaitingPayment")}
          </Badge>
        </>
      ) : null}
    </div>
  );
}

export { CollaborationsPage as Component };

import {
  ArrowRight,
  CalendarClock,
  Clapperboard,
  Download,
  Eye,
  FileSignature,
  Radio,
  Wallet,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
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

import { initials } from "../campaigns/discovery/format";
import styles from "./CollaborationsPage.module.scss";

type Column = "agreement" | "production" | "review" | "live";
const COLUMNS: { key: Column; icon: typeof FileSignature }[] = [
  { key: "agreement", icon: FileSignature },
  { key: "production", icon: Clapperboard },
  { key: "review", icon: Eye },
  { key: "live", icon: Radio },
];
const ALL = "all";

// Which board column a collaboration sits in: until the agreement is approved by both it waits
// on the agreement; then production, review, and live once completed.
function columnOf(c: CollaborationSummary): Column | null {
  if (c.status === "CANCELLED") return null;
  if (c.status === "COMPLETED") return "live";
  if (c.status === "IN_REVIEW") return "review";
  if (c.agreement_status !== "APPROVED") return "agreement";
  return "production";
}

const STAGE_SHARE: Record<Column, number> = { agreement: 0, production: 33, review: 66, live: 100 };

function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

// E07 · Collaborations board: one column per stage, the dates that matter and the spend.
// A brand picks a campaign; a creator sees every collaboration they are in.
export function CollaborationsPage() {
  const role = useAuthStore((state) => state.activeRole);
  const isBrand = role === "BRAND";
  const [campaignId, setCampaignId] = useState<string>(ALL);
  const board = useApi((signal) => proposalService.board(signal), { immediate: true });
  const campaigns = useApi((signal) => campaignService.listMine(signal), { immediate: isBrand });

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
  const campaign = (campaigns.data ?? []).find((c) => c.id === campaignId);
  const budget = campaign?.budget_max ?? null;
  const other = (c: CollaborationSummary) => (isBrand ? c.creator.name : c.brand.name);
  const today = new Date();

  const dates = live
    .filter((c) => c.status !== "COMPLETED")
    .flatMap((c) => {
      const rows: { when: string | null; what: string; who: string; slips: string }[] = [];
      if (columnOf(c) === "agreement")
        rows.push({
          when: c.created_at,
          what: trans("collaborations.board.dates.sign", { name: other(c) }),
          who: other(c),
          slips: trans("collaborations.board.dates.signSlips"),
        });
      if (c.ends_on)
        rows.push({
          when: c.ends_on,
          what: trans(
            c.status === "IN_REVIEW"
              ? "collaborations.board.dates.review"
              : "collaborations.board.dates.due",
            { name: other(c) },
          ),
          who:
            c.status === "IN_REVIEW"
              ? isBrand
                ? trans("proposals.you")
                : other(c)
              : isBrand
                ? other(c)
                : trans("proposals.you"),
          slips: trans("collaborations.board.dates.dueSlips"),
        });
      return rows;
    })
    .sort((a, b) => Date.parse(a.when ?? "") - Date.parse(b.when ?? ""));

  const exportCsv = () =>
    downloadCsv(
      `collaborations${campaignId === ALL ? "" : `-${campaignId}`}.csv`,
      ["campaign", "counterpart", "stage", "amount", "starts_on", "ends_on", "paid_at"],
      mine.map((c) => [
        c.campaign.title,
        other(c),
        c.status,
        c.agreed_amount,
        c.starts_on,
        c.ends_on,
        c.paid_at,
      ]),
    );

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={styles.titleLine}>
            {campaign
              ? trans("collaborations.board.titleFor", { campaign: campaign.title })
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
              trans(isBrand ? "collaborations.board.creators" : "collaborations.board.brands", {
                n: new Set(live.map((c) => (isBrand ? c.creator.id : c.brand.id))).size,
              }),
              trans("collaborations.board.committed", { amount: formatCurrency(committed) }),
              campaign?.ends_on
                ? trans("collaborations.board.closes", { date: shortDate(campaign.ends_on) })
                : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <div className={common.rowWrap}>
          {isBrand ? (
            <Select value={campaignId} onValueChange={setCampaignId}>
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
          {campaign ? (
            <Link
              to={paths.dashboard.campaignResults(campaign.id)}
              className={buttonVariants({ variant: "outline" })}
            >
              {trans("collaborations.board.results")}
            </Link>
          ) : null}
          {campaign ? (
            <Link
              to={paths.dashboard.campaignDetail(campaign.id)}
              className={buttonVariants({ variant: "secondary" })}
            >
              {trans("collaborations.board.openCampaign")}
              <ArrowRight data-icon="inline-end" />
            </Link>
          ) : null}
        </div>
      </header>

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
                <BoardCard key={c.id} c={c} column={key} name={other(c)} isBrand={isBrand} />
              ))
            ) : (
              <p className={styles.emptyColumn}>{trans("collaborations.board.emptyColumn")}</p>
            )}
          </div>
        ))}
      </div>
      {cancelled ? (
        <p className={common.hint}>{trans("collaborations.board.cancelled", { n: cancelled })}</p>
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
                {dates.map((d, i) => (
                  <div key={`${d.what}-${i}`} className={styles.dateRow} role="row">
                    <span role="cell" className={styles.dateWhen}>
                      {shortDate(d.when)}
                    </span>
                    <span role="cell">{d.what}</span>
                    <span role="cell">
                      {d.who === trans("proposals.you") ? (
                        <Badge className={common.badgeDestructive}>{d.who}</Badge>
                      ) : (
                        d.who
                      )}
                    </span>
                    <span role="cell" className={common.hint}>
                      {d.slips}
                    </span>
                  </div>
                ))}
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
                      {Math.round((committed / budget) * 100)}%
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
                  </p>
                </>
              ) : (
                <p className={common.hint}>{trans("collaborations.board.spend.pickCampaign")}</p>
              )}
              <dl className={styles.spendRows}>
                <div className={common.rowBetween}>
                  <dt className={common.mutedText}>
                    {trans("collaborations.board.spend.committedRow")}
                  </dt>
                  <dd className={common.numeric}>{formatCurrency(committed)}</dd>
                </div>
                <div className={common.rowBetween}>
                  <dt className={common.mutedText}>{trans("collaborations.board.spend.paid")}</dt>
                  <dd className={common.numeric}>{formatCurrency(paid)}</dd>
                </div>
                <div className={common.rowBetween}>
                  <dt className={common.mutedText}>{trans("collaborations.board.spend.toPay")}</dt>
                  <dd className={common.numeric}>{formatCurrency(committed - paid)}</dd>
                </div>
              </dl>
            </CardContent>
          </Card>
        ) : null}
      </div>
    </section>
  );
}

function BoardCard({
  c,
  column,
  name,
  isBrand,
}: {
  c: CollaborationSummary;
  column: Column;
  name: string;
  isBrand: boolean;
}) {
  return (
    <Link
      to={paths.dashboard.collaborationDetail(c.id)}
      className={mergeClassProp(
        styles.card,
        column === "review" && isBrand && styles.cardAttention,
      )}
    >
      <span className={styles.cardHead}>
        <span className={styles.avatar} aria-hidden>
          {initials(name)}
        </span>
        <span className={common.textColumn}>
          <strong>{name}</strong>
          <span className={common.hint}>
            {c.campaign.title}
            {c.ends_on
              ? ` · ${trans("collaborations.board.due", { date: shortDate(c.ends_on) })}`
              : ""}
          </span>
        </span>
        <span className={styles.amount}>
          {c.agreed_amount !== null ? formatCurrency(c.agreed_amount, c.currency) : "—"}
        </span>
      </span>
      {column === "agreement" ? (
        <Badge variant="outline">
          {c.agreement_status
            ? trans(`collaborations.agreementStatus.${c.agreement_status}` as never) ||
              c.agreement_status
            : trans("collaborations.board.noAgreement")}
        </Badge>
      ) : null}
      {column === "review" ? (
        <span className={styles.reviewNote}>
          {trans(
            isBrand ? "collaborations.board.reviewBrand" : "collaborations.board.reviewCreator",
          )}
        </span>
      ) : null}
      {column === "live" ? (
        <Badge className={c.paid_at ? common.badgeSuccess : common.badgeWarning}>
          {c.paid_at
            ? trans("collaborations.board.paidOn", { date: shortDate(c.paid_at) })
            : trans("collaborations.board.awaitingPayment")}
        </Badge>
      ) : null}
      <span className={styles.stageLine}>
        <span className={common.hint}>{trans("collaborations.board.progress")}</span>
        <Progress value={STAGE_SHARE[column]} className={styles.stageBar} />
      </span>
    </Link>
  );
}

export { CollaborationsPage as Component };

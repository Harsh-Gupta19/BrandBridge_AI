import {
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  Check,
  CircleAlert,
  FileText,
  Info,
  MessageSquare,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertAction, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@/components/ui/input-group";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { proposalService } from "@/services/Proposals/proposalService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { InviteDraftItem } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "./Breadcrumb";
import { bundleLabel, initials, percent, shortDate } from "./format";
import styles from "./InvitePage.module.scss";
import { useShortlist } from "./useShortlist";

const MESSAGE_LIMIT = 2000;

interface Row {
  item: InviteDraftItem;
  amount: string;
  message: string;
  /** The draft as it arrived, to tell an untouched message from an edited one. */
  draft: string;
  result?: { ok: true; id: string } | { ok: false; error: string };
}

// E05 · Invite the shortlist: an amount and a personal message per creator; each invitation
// becomes an ordinary proposal, exactly like a creator applying.
export function InvitePage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const { navigateTo } = useAppNavigate();
  const shortlist = useShortlist(id);
  const creatorIds = useMemo(
    () => (params.get("creators") ?? "").split(",").filter(Boolean),
    [params],
  );
  const [rows, setRows] = useState<Row[]>([]);
  const [active, setActive] = useState(0);
  const drafts = useApi((signal) => recommendationService.inviteDrafts(signal, id, creatorIds), {
    onSuccess: (data) => {
      // The message editor opens on the first creator who can still be invited.
      setActive(Math.max(0, data.items.findIndex((item) => !item.open_proposal)));
      setRows(
        data.items.map((item) => ({
          item,
          amount: item.quote !== null ? String(Math.round(item.quote)) : "",
          message: item.draft,
          draft: item.draft,
        })),
      );
    },
  });
  const { execute: loadDrafts } = drafts;
  useEffect(() => {
    if (creatorIds.length) void loadDrafts();
  }, [loadDrafts, creatorIds]);

  // Regenerate asks for one creator's draft again and leaves every amount and other message.
  const redraft = useApi(
    (signal, creatorId: string) => recommendationService.inviteDrafts(signal, id, [creatorId]),
    {
      onSuccess: (data) => {
        const fresh = data.items[0];
        if (!fresh) return;
        setRows((prev) =>
          prev.map((r) =>
            r.item.creator_id === fresh.creator_id
              ? {
                  ...r,
                  item: { ...r.item, draft_source: fresh.draft_source },
                  message: fresh.draft,
                  draft: fresh.draft,
                }
              : r,
          ),
        );
      },
    },
  );

  const send = useApi(async (signal) => {
    const next: Row[] = [];
    for (const row of rows) {
      if (row.item.open_proposal || row.result?.ok) {
        next.push(row);
        continue;
      }
      try {
        const { data } = await proposalService.invite(signal, id, {
          creator_id: row.item.creator_id,
          amount: row.amount ? Number(row.amount) : null,
          message: row.message.trim() || null,
          match_score_id: row.item.match_score_id,
        });
        next.push({ ...row, result: { ok: true, id: data.id } });
      } catch (error) {
        const message =
          (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail ??
          (error as Error).message;
        next.push({ ...row, result: { ok: false, error: String(message) } });
      }
    }
    setRows(next);
    const sent = next.filter((r) => r.result?.ok).map((r) => r.item.creator_id);
    shortlist.remove(sent);
    // Every invitation went out: on to the proposals inbox (E06). A failure keeps the brand here.
    if (sent.length && !next.some((r) => r.result && !r.result.ok))
      navigateTo(paths.dashboard.proposals);
    return { data: next } as never;
  });

  if (!creatorIds.length)
    return (
      <section className={styles.root}>
        <Empty>
          <EmptyHeader>
            <EmptyTitle>{trans("invite.emptyTitle")}</EmptyTitle>
            <EmptyDescription>{trans("invite.empty")}</EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <Link to={paths.dashboard.campaignRecommendations(id)} className={buttonVariants()}>
              <ArrowLeft data-icon="inline-start" />
              {trans("invite.backToList")}
            </Link>
          </EmptyContent>
        </Empty>
      </section>
    );
  if (drafts.error)
    return <ErrorScreen error={drafts.error} onRetry={() => void drafts.execute()} />;
  if (!drafts.data || (drafts.isLoading && !rows.length)) return <PageLoader />;
  const d = drafts.data;
  if (!rows.length)
    return (
      <section className={styles.root}>
        <Empty>
          <EmptyHeader>
            <EmptyTitle>{trans("invite.emptyTitle")}</EmptyTitle>
            <EmptyDescription>{trans("invite.empty")}</EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <Link to={paths.dashboard.campaignRecommendations(id)} className={buttonVariants()}>
              <ArrowLeft data-icon="inline-start" />
              {trans("invite.backToList")}
            </Link>
          </EmptyContent>
        </Empty>
      </section>
    );

  const cap = d.max_rate_inr;
  const budget = d.budget_max;
  const sendable = rows.filter((r) => !r.item.open_proposal && !r.result?.ok);
  const committed = sendable.reduce((s, r) => s + (Number(r.amount) || 0), 0);
  const current = rows[Math.min(active, rows.length - 1)];
  const currentLocked = current.item.open_proposal || current.result?.ok === true;
  const belowCard = sendable.filter(
    (r) => r.item.quote !== null && Number(r.amount) > 0 && Number(r.amount) < r.item.quote,
  );
  const overCap = cap !== null ? sendable.filter((r) => Number(r.amount) > cap) : [];
  const sentCount = rows.filter((r) => r.result?.ok).length;
  const failed = rows.filter((r) => r.result && !r.result.ok);
  const update = (index: number, patch: Partial<Row>) =>
    setRows((prev) => prev.map((r, i) => (i === index ? { ...r, ...patch } : r)));
  const sendableCount = sendable.length;

  return (
    <section className={styles.root}>
      <Breadcrumb
        items={[
          { label: trans("nav.campaigns"), to: paths.dashboard.campaigns },
          { label: d.title, to: paths.dashboard.campaignDetail(id) },
          { label: trans("discovery.list.crumb"), to: paths.dashboard.campaignRecommendations(id) },
          { label: trans("invite.crumb") },
        ]}
      />
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>
            {rows.length === 1
              ? trans("invite.titleOne")
              : trans("invite.title", { count: rows.length })}
          </h1>
          <p className={common.pageDescription}>
            {[
              d.title,
              bundleLabel(d.content_types),
              d.starts_on || d.ends_on
                ? trans("invite.windowPart", {
                    from: shortDate(d.starts_on) || "…",
                    to: shortDate(d.ends_on) || "…",
                  })
                : null,
              cap !== null
                ? trans("invite.capPart", { cap: formatCurrency(cap) })
                : trans("invite.noCap"),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <Link
          to={paths.dashboard.campaignRecommendations(id)}
          className={buttonVariants({ variant: "outline" })}
        >
          <ArrowLeft data-icon="inline-start" />
          {trans("invite.backToList")}
        </Link>
      </header>

      <div className={styles.columns}>
        <div className={styles.main}>
          <Card className={common.cardRoomy}>
            <CardHeader className={styles.whoHeader}>
              <div className={common.stackTight}>
                <CardTitle className={common.cardTitle}>{trans("invite.whoTitle")}</CardTitle>
                <CardDescription>{trans("invite.whoBody")}</CardDescription>
              </div>
              <Link
                to={paths.dashboard.campaignRecommendations(id)}
                className={buttonVariants({ variant: "outline" })}
              >
                <Plus data-icon="inline-start" />
                {trans("invite.addCreator")}
              </Link>
            </CardHeader>
            <CardContent>
              <div className={styles.head}>
                <span>{trans("invite.columns.creator")}</span>
                <span>{trans("invite.columns.deliverables")}</span>
                <span className={styles.number}>{trans("invite.columns.card")}</span>
                <span>{trans("invite.columns.offer")}</span>
                <span />
              </div>
              {rows.map((row, i) => {
                const amount = Number(row.amount) || 0;
                const quote = row.item.quote;
                const diff = quote ? Math.round(((amount - quote) / quote) * 100) : null;
                const locked = row.item.open_proposal || row.result?.ok === true;
                return (
                  <div key={row.item.creator_id} className={styles.row}>
                    <span className={styles.creator}>
                      <span className={styles.avatar} aria-hidden>
                        {initials(row.item.display_name)}
                      </span>
                      <span className={common.textColumn}>
                        <Link
                          to={paths.dashboard.creatorDetailFor(row.item.creator_id, id)}
                          className={styles.name}
                        >
                          {row.item.display_name}
                        </Link>
                        {row.item.rank !== null ? (
                          <span className={common.hint}>
                            {trans("invite.rankMatch", {
                              rank: row.item.rank,
                              match: percent(row.item.reciprocal),
                            })}
                          </span>
                        ) : null}
                      </span>
                    </span>
                    <span>{bundleLabel(row.item.deliverables) || "—"}</span>
                    <span className={mergeClassProp(common.numeric, styles.number)}>
                      {quote !== null ? formatCurrency(quote) : trans("invite.noCard")}
                    </span>
                    <InputGroup className={styles.amount}>
                      <InputGroupAddon>
                        <InputGroupText>{trans("invite.rupee")}</InputGroupText>
                      </InputGroupAddon>
                      <InputGroupInput
                        type="number"
                        min={0}
                        step={500}
                        value={row.amount}
                        onChange={(e) => update(i, { amount: e.target.value })}
                        disabled={locked}
                        aria-label={`${trans("invite.columns.offer")}: ${row.item.display_name}`}
                        aria-invalid={!locked && cap !== null && amount > cap}
                      />
                    </InputGroup>
                    <span className={styles.status}>
                      {row.item.open_proposal ? (
                        <Badge variant="secondary" className={styles.statusLong}>
                          {trans("invite.alreadyOpen")}
                        </Badge>
                      ) : row.result?.ok ? (
                        <Badge className={common.badgeSuccess}>
                          <Check aria-hidden />
                          {trans("invite.sentBadge")}
                        </Badge>
                      ) : cap !== null && amount > cap ? (
                        <Badge className={common.badgeDestructive}>
                          {trans("invite.aboveCap")}
                        </Badge>
                      ) : diff === null || !amount ? null : diff === 0 ? (
                        <Badge className={common.badgeSuccess}>
                          <Check aria-hidden />
                          {trans("invite.atCard")}
                        </Badge>
                      ) : diff < 0 ? (
                        <Badge className={common.badgeWarning}>
                          <ArrowDown aria-hidden />
                          {trans("invite.belowCard", { pct: diff })}
                        </Badge>
                      ) : (
                        <Badge variant="secondary">
                          <ArrowUp aria-hidden />
                          {trans("invite.aboveCard", { pct: diff })}
                        </Badge>
                      )}
                    </span>
                  </div>
                );
              })}
              <p className={styles.total}>
                <span>
                  {sendableCount === 1 ? trans("invite.committedOne") : trans("invite.committed")}
                </span>
                <span className={styles.totalValue}>
                  <span className={styles.totalAmount}>{formatCurrency(committed)}</span>
                  {budget ? (
                    <span className={common.mutedText}>
                      {trans("invite.ofBudget", { budget: formatCurrency(budget) })}
                    </span>
                  ) : null}
                </span>
              </p>
            </CardContent>
          </Card>

          {overCap.length && cap !== null ? (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertTitle>
                {trans("invite.aboveCapTitle", { name: overCap[0].item.display_name })}
              </AlertTitle>
              <AlertDescription>
                {trans("invite.aboveCapBody", { cap: formatCurrency(cap) })}
              </AlertDescription>
            </Alert>
          ) : null}

          {belowCard.length ? (
            <Alert className={styles.nudge}>
              <TriangleAlert aria-hidden />
              <AlertTitle>
                {trans("invite.nudge", {
                  name: belowCard[0].item.display_name,
                  pct: Math.round(
                    (((belowCard[0].item.quote ?? 0) - Number(belowCard[0].amount)) /
                      (belowCard[0].item.quote ?? 1)) *
                      100,
                  ),
                })}
              </AlertTitle>
              <AlertDescription>
                {trans("invite.nudgeBody", { cap: cap !== null ? formatCurrency(cap) : "—" })}
              </AlertDescription>
              <AlertAction>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    setRows((prev) =>
                      prev.map((r) =>
                        belowCard.includes(r) && r.item.quote !== null
                          ? { ...r, amount: String(Math.round(r.item.quote)) }
                          : r,
                      ),
                    )
                  }
                >
                  {trans("invite.offerCard")}
                </Button>
              </AlertAction>
            </Alert>
          ) : null}

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <MessageSquare className={common.iconMuted} aria-hidden />
                {trans("invite.messageTitle")}
              </CardTitle>
              <CardDescription>{trans("invite.messageBody")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stack}>
              <div className={styles.tabs}>
                <Tabs
                  value={String(Math.min(active, rows.length - 1))}
                  onValueChange={(v) => setActive(Number(v))}
                >
                  <TabsList>
                    {rows.map((row, i) => (
                      <TabsTrigger key={row.item.creator_id} value={String(i)}>
                        {row.item.display_name}
                      </TabsTrigger>
                    ))}
                  </TabsList>
                </Tabs>
                <Badge variant="outline">
                  <Sparkles aria-hidden />
                  {trans(`invite.draft.${current.item.draft_source}`)}
                </Badge>
              </div>
              <Textarea
                className={styles.editor}
                value={current.message}
                onChange={(e) => update(rows.indexOf(current), { message: e.target.value })}
                maxLength={MESSAGE_LIMIT}
                rows={7}
                disabled={currentLocked}
                aria-label={trans("invite.messageFor", { name: current.item.display_name })}
              />
              <p className={styles.count}>
                {current.message.length.toLocaleString("en-IN")} /{" "}
                {MESSAGE_LIMIT.toLocaleString("en-IN")}
              </p>
              <div className={styles.editorFooter}>
                <span className={styles.editorHint}>
                  <Info className={common.iconSmall} aria-hidden />
                  <span>
                    {!currentLocked && current.message === current.draft ? (
                      <strong className={styles.untouched}>{trans("invite.untouched")} </strong>
                    ) : null}
                    {trans("invite.editHint")}
                  </span>
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => void redraft.execute(current.item.creator_id)}
                  disabled={redraft.isLoading || currentLocked}
                >
                  {redraft.isLoading ? (
                    <Spinner data-icon="inline-start" />
                  ) : (
                    <RefreshCw data-icon="inline-start" />
                  )}
                  {trans("invite.regenerate")}
                </Button>
              </div>
              {redraft.error ? <p className={common.hint}>{redraft.error.message}</p> : null}
            </CardContent>
          </Card>
        </div>

        <aside className={styles.side}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Send className={common.iconMuted} aria-hidden />
                {trans("invite.sendTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stack}>
              <p className={styles.invitations}>
                <span className={styles.avatars} aria-hidden>
                  {sendable.slice(0, 4).map((r) => (
                    <span key={r.item.creator_id} className={styles.avatarSmall}>
                      {initials(r.item.display_name)}
                    </span>
                  ))}
                </span>
                <span>
                  {sendableCount === 1
                    ? trans("invite.invitationsOne")
                    : trans("invite.invitations", { count: sendableCount })}
                </span>
              </p>
              {budget && sendableCount ? (
                <>
                  <span className={styles.budgetBar} aria-hidden>
                    <span
                      className={styles.budgetFill}
                      style={{ width: `${Math.min(100, Math.round((committed / budget) * 100))}%` }}
                    />
                  </span>
                  <p className={common.hint}>
                    {trans("invite.budgetLine", {
                      share: Math.round((committed / budget) * 100),
                      left: formatCurrency(Math.max(0, budget - committed)),
                    })}
                  </p>
                </>
              ) : null}
              {!sendableCount && !sentCount ? (
                <Alert className={common.calloutMuted}>
                  <AlertTitle>{trans("invite.allOpenTitle")}</AlertTitle>
                  <AlertDescription>{trans("invite.allOpenBody")}</AlertDescription>
                </Alert>
              ) : null}
              <Button
                type="button"
                size="lg"
                onClick={() => void send.execute()}
                disabled={send.isLoading || sendableCount === 0 || overCap.length > 0}
              >
                {send.isLoading ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <Send data-icon="inline-start" />
                )}
                {sendableCount === 1
                  ? trans("invite.sendOne")
                  : trans("invite.send", { count: sendableCount })}
              </Button>
              {sentCount || failed.length ? (
                <div className={styles.result}>
                  {sentCount ? (
                    <Badge className={common.badgeSuccess}>
                      {sentCount === 1
                        ? trans("invite.sentOne")
                        : trans("invite.sent", { count: sentCount })}
                    </Badge>
                  ) : null}
                  {failed.map((r) => (
                    <span key={r.item.creator_id} className={styles.failure}>
                      {trans("invite.failed", {
                        name: r.item.display_name,
                        error: r.result && !r.result.ok ? r.result.error : "",
                      })}
                    </span>
                  ))}
                </div>
              ) : null}
              <Link
                to={paths.dashboard.proposals}
                className={buttonVariants({ variant: "ghost", size: "sm" })}
              >
                {trans("invite.openProposals")}
              </Link>
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <FileText className={common.iconMuted} aria-hidden />
                {trans("invite.createsTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <dl className={styles.facts}>
                {(["proposal", "version", "rank", "ai"] as const).map((k) => (
                  <div key={k} className={styles.fact}>
                    <dt className={common.eyebrow}>{trans(`invite.createsLabel.${k}`)}</dt>
                    <dd>{trans(`invite.creates.${k}`)}</dd>
                  </div>
                ))}
              </dl>
              <p className={common.hint}>{trans("invite.createsNote")}</p>
            </CardContent>
          </Card>
        </aside>
      </div>
    </section>
  );
}

export { InvitePage as Component };

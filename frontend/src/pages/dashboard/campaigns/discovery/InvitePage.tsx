import { ArrowLeft, RefreshCw, Send, Sparkles } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { proposalService } from "@/services/Proposals/proposalService";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { InviteDraftItem } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "./Breadcrumb";
import { initials, percent } from "./format";
import styles from "./InvitePage.module.scss";

interface Row {
  item: InviteDraftItem;
  amount: string;
  message: string;
  result?: { ok: true; id: string } | { ok: false; error: string };
}

// E05 · Invite the shortlist: an amount and a personal message per creator; each invitation
// becomes an ordinary proposal, exactly like a creator applying.
export function InvitePage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const creatorIds = useMemo(
    () => (params.get("creators") ?? "").split(",").filter(Boolean),
    [params],
  );
  const [rows, setRows] = useState<Row[]>([]);
  const [active, setActive] = useState(0);
  const drafts = useApi((signal) => recommendationService.inviteDrafts(signal, id, creatorIds), {
    onSuccess: (data) =>
      setRows(
        data.items.map((item) => ({
          item,
          amount: item.quote !== null ? String(Math.round(item.quote)) : "",
          message: item.draft,
        })),
      ),
  });
  const { execute: loadDrafts } = drafts;
  useEffect(() => {
    if (creatorIds.length) void loadDrafts();
  }, [loadDrafts, creatorIds]);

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
    return { data: next } as never;
  });

  if (!creatorIds.length)
    return (
      <section className={styles.root}>
        <p className={common.hint}>{trans("invite.empty")}</p>
        <Link to={paths.dashboard.campaignRecommendations(id)} className={buttonVariants()}>
          {trans("invite.backToList")}
        </Link>
      </section>
    );
  if (drafts.error)
    return <ErrorScreen error={drafts.error} onRetry={() => void drafts.execute()} />;
  if (!drafts.data || !rows.length) return <PageLoader />;
  const d = drafts.data;
  const cap = d.max_rate_inr;
  const budget = d.budget_max;
  const sendable = rows.filter((r) => !r.item.open_proposal && !r.result?.ok);
  const committed = rows.reduce((s, r) => s + (Number(r.amount) || 0), 0);
  const current = rows[Math.min(active, rows.length - 1)];
  const belowCard = rows.filter(
    (r) => r.item.quote !== null && Number(r.amount) > 0 && Number(r.amount) < r.item.quote,
  );
  const sentCount = rows.filter((r) => r.result?.ok).length;
  const update = (index: number, patch: Partial<Row>) =>
    setRows((prev) => prev.map((r, i) => (i === index ? { ...r, ...patch } : r)));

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
          <h1 className={common.pageTitle}>{trans("invite.title", { count: rows.length })}</h1>
          <p className={common.pageDescription}>
            {trans("invite.subtitle", {
              deliverables: d.content_types.join(" + ") || "—",
              window: [d.starts_on, d.ends_on].filter(Boolean).join(" → ") || "—",
              cap: cap !== null ? formatCurrency(cap) : trans("invite.noCap"),
            })}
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
        <div className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("invite.whoTitle")}</CardTitle>
              <CardDescription>{trans("invite.whoBody")}</CardDescription>
            </CardHeader>
            <CardContent>
              <div className={styles.head}>
                <span>{trans("invite.columns.creator")}</span>
                <span>{trans("invite.columns.deliverables")}</span>
                <span>{trans("invite.columns.card")}</span>
                <span>{trans("invite.columns.offer")}</span>
                <span />
              </div>
              {rows.map((row, i) => {
                const amount = Number(row.amount) || 0;
                const quote = row.item.quote;
                const diff = quote ? Math.round(((amount - quote) / quote) * 100) : null;
                return (
                  <div key={row.item.creator_id} className={styles.row}>
                    <span className={styles.creator}>
                      <span className={styles.avatar}>{initials(row.item.display_name)}</span>
                      <span className={common.textColumn}>
                        <span>{row.item.display_name}</span>
                        <span className={common.hint}>
                          {row.item.rank !== null
                            ? trans("invite.rankMatch", {
                                rank: row.item.rank,
                                match: percent(row.item.reciprocal),
                              })
                            : ""}
                        </span>
                      </span>
                    </span>
                    <span>{row.item.deliverables.join(" + ") || "—"}</span>
                    <span className={common.numeric}>
                      {quote !== null ? formatCurrency(quote) : trans("invite.noCard")}
                    </span>
                    <Input
                      className={styles.amount}
                      type="number"
                      min={0}
                      step={500}
                      value={row.amount}
                      onChange={(e) => update(i, { amount: e.target.value })}
                      disabled={row.item.open_proposal || row.result?.ok === true}
                      aria-label={trans("invite.columns.offer")}
                    />
                    <span>
                      {row.item.open_proposal ? (
                        <Badge variant="secondary">{trans("invite.alreadyOpen")}</Badge>
                      ) : row.result?.ok ? (
                        <Badge className={common.badgeSuccess}>
                          {trans("invite.draft.AI") && "✓"}
                        </Badge>
                      ) : cap !== null && amount > cap ? (
                        <Badge className={common.badgeDestructive}>
                          {trans("invite.aboveCap")}
                        </Badge>
                      ) : diff === null ? null : diff === 0 ? (
                        <Badge className={common.badgeSuccess}>{trans("invite.atCard")}</Badge>
                      ) : diff < 0 ? (
                        <Badge className={common.badgeWarning}>
                          {trans("invite.belowCard", { pct: diff })}
                        </Badge>
                      ) : (
                        <Badge variant="secondary">
                          {trans("invite.aboveCard", { pct: diff })}
                        </Badge>
                      )}
                    </span>
                  </div>
                );
              })}
              <p className={styles.total}>
                <span>{trans("invite.committed")}</span>
                <span className={common.numeric}>
                  {formatCurrency(committed)}
                  {budget ? ` ${trans("invite.ofBudget", { budget: formatCurrency(budget) })}` : ""}
                </span>
              </p>
            </CardContent>
          </Card>

          {belowCard.length ? (
            <div className={styles.nudge}>
              <span>
                <strong>
                  {trans("invite.nudge", {
                    name: belowCard[0].item.display_name,
                    pct: Math.round(
                      ((belowCard[0].item.quote! - Number(belowCard[0].amount)) /
                        belowCard[0].item.quote!) *
                        100,
                    ),
                  })}
                </strong>
                <br />
                {trans("invite.nudgeBody", { cap: cap !== null ? formatCurrency(cap) : "—" })}
              </span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  setRows((prev) =>
                    prev.map((r) =>
                      r.item.quote !== null
                        ? { ...r, amount: String(Math.round(r.item.quote)) }
                        : r,
                    ),
                  )
                }
              >
                {trans("invite.offerCard")}
              </Button>
            </div>
          ) : null}

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("invite.messageTitle")}</CardTitle>
              <CardDescription>{trans("invite.messageBody")}</CardDescription>
            </CardHeader>
            <CardContent className={common.stack}>
              <div className={styles.tabs}>
                <div className={common.rowWrap}>
                  {rows.map((row, i) => (
                    <Button
                      key={row.item.creator_id}
                      type="button"
                      size="sm"
                      variant={i === active ? "default" : "outline"}
                      onClick={() => setActive(i)}
                    >
                      {row.item.display_name}
                    </Button>
                  ))}
                </div>
                <Badge variant="outline">
                  <Sparkles className={common.iconSmall} aria-hidden />{" "}
                  {trans(`invite.draft.${current.item.draft_source}` as never)}
                </Badge>
              </div>
              <Textarea
                className={styles.editor}
                value={current.message}
                onChange={(e) => update(rows.indexOf(current), { message: e.target.value })}
                maxLength={2000}
                rows={7}
                disabled={current.item.open_proposal || current.result?.ok === true}
              />
              <div className={styles.editorFooter}>
                <span>{trans("invite.editHint")}</span>
                <span className={common.row}>
                  {current.message.length} / 2000
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void drafts.execute()}
                    disabled={drafts.isLoading}
                  >
                    <RefreshCw data-icon="inline-start" />
                    {trans("invite.regenerate")}
                  </Button>
                </span>
              </div>
            </CardContent>
          </Card>
        </div>

        <aside className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Send className={common.iconMuted} aria-hidden />
                {trans("invite.sendTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={common.stack}>
              <p className={mergeClassProp(common.row, styles.total)}>
                <span>{trans("invite.invitations", { count: sendable.length })}</span>
                <span className={common.numeric}>{formatCurrency(committed)}</span>
              </p>
              {budget ? (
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
              <Button
                type="button"
                size="lg"
                onClick={() => void send.execute()}
                disabled={send.isLoading || sendable.length === 0}
              >
                {send.isLoading ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <Send data-icon="inline-start" />
                )}
                {trans("invite.send", { count: sendable.length })}
              </Button>
              {sentCount || rows.some((r) => r.result && !r.result.ok) ? (
                <div className={styles.result}>
                  {sentCount ? (
                    <span>
                      <Badge className={common.badgeSuccess}>
                        {trans("invite.sent", { count: sentCount })}
                      </Badge>{" "}
                      <Link to={paths.dashboard.proposals} className={common.link}>
                        {trans("invite.openProposals")}
                      </Link>
                    </span>
                  ) : null}
                  {rows
                    .filter((r) => r.result && !r.result.ok)
                    .map((r) => (
                      <span key={r.item.creator_id} className={common.hint}>
                        {trans("invite.failed", {
                          name: r.item.display_name,
                          error: r.result && !r.result.ok ? r.result.error : "",
                        })}
                      </span>
                    ))}
                </div>
              ) : null}
            </CardContent>
          </Card>

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("invite.createsTitle")}</CardTitle>
            </CardHeader>
            <CardContent className={common.stackSmall}>
              <dl className={styles.facts}>
                {(["proposal", "version", "rank", "ai"] as const).map((k) => (
                  <div key={k} className={styles.fact}>
                    <dt className={styles.factLabel}>{k}</dt>
                    <dd>{trans(`invite.creates.${k}` as never)}</dd>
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

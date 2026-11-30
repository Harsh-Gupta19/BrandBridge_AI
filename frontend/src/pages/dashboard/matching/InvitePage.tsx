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
  TriangleAlert,
  WandSparkles,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
import { isAiChainsEnabled, isAiWorkflowEnabled } from "@/features/ai/flags";
import { bundleText, dateWindow, percent, rupees, toneOf } from "@/features/matching/format";
import { Crumbs, InitialsAvatar } from "@/features/matching/MatchParts";
import { useShortlist } from "@/features/matching/useShortlist";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { aiService } from "@/services/Ai/aiService";
import { workflowService } from "@/services/Ai/workflowService";
import { normalizeError } from "@/services/apiError";
import { proposalService } from "@/services/Proposals/proposalService";
import { type InviteCreator, MESSAGE_LIMIT } from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { draftOffCard } from "./inviteDraft";
import styles from "./InvitePage.module.scss";

/** Where the message in the editor came from (the badge above it). */
type DraftSource = "ai" | "template" | "saved";

interface Row {
  item: InviteCreator;
  amount: string;
  message: string;
  /** The message as it arrived, to tell an untouched draft from an edited one. */
  draft: string;
  source: DraftSource;
  /** The AI draft's run: sent with the invitation so the server can mark it AI-assisted. */
  runId: string | null;
  drafting: boolean;
  result?: { ok: true; status: string } | { ok: false; error: string };
}

const rowFrom = (item: InviteCreator): Row => ({
  item,
  amount:
    item.draft_amount != null
      ? String(Math.round(item.draft_amount))
      : item.card_total != null
        ? String(Math.round(item.card_total))
        : "",
  message: item.draft_message ?? item.template_message,
  draft: item.draft_message ?? item.template_message,
  source: item.draft_message == null ? "template" : item.draft_ai_assisted ? "ai" : "saved",
  runId: null,
  drafting: false,
});

const inr = (value: number) => `₹${rupees(value)}`;

// E05 · Invite the shortlist (screens v8, Flow 06 · 5 of 5): an amount and a personal message
// per creator. Each invitation becomes an ordinary proposal, exactly like a creator applying.
// The message starts as the AI-assisted draft (LangChain proposal_draft_v1) when AI is on, else
// the plain template; it is always editable and nothing is sent until the brand presses Send.
export function InvitePage() {
  const { id = "" } = useParams();
  const { navigateTo } = useAppNavigate();
  const [params] = useSearchParams();
  const shortlist = useShortlist(id);
  const creatorIds = useMemo(
    () => (params.get("creators") ?? "").split(",").filter(Boolean),
    [params],
  );
  const aiOn = isAiChainsEnabled();
  const [rows, setRows] = useState<Row[]>([]);
  const [active, setActive] = useState(0);
  const update = useCallback(
    (creatorId: string, patch: Partial<Row>) =>
      setRows((prev) =>
        prev.map((r) => (r.item.creator_id === creatorId ? { ...r, ...patch } : r)),
      ),
    [],
  );

  // One AI draft for one creator. A template answer (AI off, failed, or a number that did not
  // check out) keeps the message as it is; an edited message is never overwritten on load.
  const aborts = useRef<AbortController[]>([]);
  const draftFor = useCallback(
    async (creatorId: string, replaceEdited: boolean) => {
      const controller = new AbortController();
      aborts.current.push(controller);
      update(creatorId, { drafting: true });
      try {
        const { data } = await aiService.proposalDraft(controller.signal, id, creatorId);
        setRows((prev) =>
          prev.map((r) => {
            if (r.item.creator_id !== creatorId) return r;
            const untouched = r.message === r.draft;
            if (data.source !== "ai" || (!untouched && !replaceEdited))
              return { ...r, drafting: false };
            return {
              ...r,
              message: data.message,
              draft: data.message,
              source: "ai",
              runId: data.run_id,
              drafting: false,
            };
          }),
        );
      } catch {
        if (!controller.signal.aborted) update(creatorId, { drafting: false });
      }
    },
    [id, update],
  );
  useEffect(() => () => aborts.current.forEach((c) => c.abort()), []);

  // With the LangGraph flow on (F12), the drafts come from one graph run instead: it starts on the
  // shortlist, stops at the human-approval interrupt, and the brand's Invite (E01 / E02 / E04)
  // is the approval that resumes it; the draft node saves each AI draft as a DRAFT invitation,
  // which the page then reloads. Same screen, same badge. A failed run falls back to the chain.
  const workflowRan = useRef(false);
  const runWorkflow = useCallback(
    async (creatorIds: string[]) => {
      const controller = new AbortController();
      aborts.current.push(controller);
      creatorIds.forEach((c) => update(c, { drafting: true }));
      try {
        const { data: run } = await workflowService.start(controller.signal, id, creatorIds);
        if (run.state !== "waiting_for_approval") throw new Error(run.state);
        await workflowService.approve(controller.signal, run.run_id, creatorIds);
        return true;
      } catch {
        if (controller.signal.aborted) return false;
        creatorIds.forEach((c) => void draftFor(c, false));
        return false;
      }
    },
    [id, update, draftFor],
  );

  const page = useApi(proposalService.invitePage, {
    onSuccess: (data) => {
      const next = data.creators.map(rowFrom);
      setRows(next);
      // The editor opens on the first creator who can still be invited.
      setActive(
        Math.max(
          0,
          next.findIndex((r) => !r.item.open_proposal),
        ),
      );
      const waiting = next
        .filter((r) => !r.item.open_proposal && r.source === "template")
        .map((r) => r.item.creator_id);
      if (!aiOn || !waiting.length) return;
      if (isAiWorkflowEnabled() && !workflowRan.current) {
        workflowRan.current = true;
        void runWorkflow(waiting).then((ok) => {
          if (ok) void load(id, creatorIdsRef.current);
        });
      } else waiting.forEach((c) => void draftFor(c, false));
    },
  });
  const { execute: load } = page;
  const creatorIdsRef = useRef(creatorIds);
  creatorIdsRef.current = creatorIds;
  useEffect(() => {
    if (creatorIds.length) void load(id, creatorIds);
  }, [load, id, creatorIds]);

  // Send (SUBMITTED) or Save as draft (DRAFT): one invitation per creator, each on its own so a
  // failure for one creator keeps the others.
  const submit = useApi(async (signal, status: "SUBMITTED" | "DRAFT") => {
    const done: string[] = [];
    let failed = false;
    for (const row of rows) {
      if (row.item.open_proposal || (row.result?.ok && row.result.status === "SUBMITTED")) continue;
      try {
        const { data } = await proposalService.invite(signal, id, {
          creator_id: row.item.creator_id,
          amount: row.amount ? Number(row.amount) : null,
          message: row.message.trim() || null,
          status,
          ai_draft_run_id: row.source === "ai" ? row.runId : null,
        });
        update(row.item.creator_id, { result: { ok: true, status: data.status } });
        if (status === "SUBMITTED") done.push(row.item.creator_id);
      } catch (error) {
        failed = true;
        update(row.item.creator_id, {
          result: { ok: false, error: normalizeError(error).message },
        });
      }
    }
    shortlist.remove(done);
    // "Send 2 invitations → E06": every invitation went out, on to the campaign's proposals.
    // A failure keeps the brand here to see which one and why.
    if (status === "SUBMITTED" && done.length && !failed)
      navigateTo(paths.dashboard.proposalsFor(id));
    return { data: done } as never;
  });

  const empty = (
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
  if (!creatorIds.length) return empty;
  if (page.error)
    return <ErrorScreen error={page.error} onRetry={() => void load(id, creatorIds)} />;
  if (!page.data) return <PageLoader />;
  if (!rows.length) return empty;
  const d = page.data;

  const cap = d.cap;
  const budget = d.budget_max;
  const isSent = (r: Row) => r.result?.ok === true && r.result.status === "SUBMITTED";
  const sendable = rows.filter((r) => !r.item.open_proposal && !isSent(r));
  const committed = sendable.reduce((sum, r) => sum + (Number(r.amount) || 0), 0);
  const current = rows[Math.min(active, rows.length - 1)];
  const currentLocked = current.item.open_proposal || isSent(current);
  const belowCard = sendable.filter(
    (r) =>
      r.item.card_total != null && Number(r.amount) > 0 && Number(r.amount) < r.item.card_total,
  );
  const overCap = cap != null ? sendable.filter((r) => Number(r.amount) > cap) : [];
  const missing = sendable.filter((r) => !(Number(r.amount) > 0));
  const sentCount = rows.filter(isSent).length;
  const savedCount = rows.filter((r) => r.result?.ok && r.result.status === "DRAFT").length;
  const failed = rows.filter((r) => r.result && !r.result.ok);
  const count = sendable.length;
  const nudged = belowCard[0];
  // Wait for the AI drafts still being written, so the template is never sent by accident.
  const drafting = sendable.some((r) => r.drafting);
  const busy = submit.isLoading || drafting;
  // Everything that could be sent was sent.
  const done = count === 0 && sentCount > 0;

  return (
    <section className={styles.root}>
      <Crumbs
        items={[
          { label: trans("matching.discover.crumbCampaigns"), to: paths.dashboard.campaigns },
          { label: d.title, to: paths.dashboard.campaignDetail(id) },
          {
            label: trans("matching.discover.crumbDiscover"),
            to: paths.dashboard.campaignRecommendations(id),
          },
          { label: trans("invite.crumb") },
        ]}
      />
      <header className={styles.header}>
        <div className={common.stackTight}>
          <h1 className={common.pageTitle}>
            {rows.length === 1
              ? trans("invite.titleOne")
              : trans("invite.title", { count: rows.length })}
          </h1>
          <p className={common.pageDescription}>
            {[
              d.title,
              bundleText(d.deliverables),
              d.starts_on || d.ends_on
                ? trans("invite.windowPart", { window: dateWindow(d.starts_on, d.ends_on) })
                : null,
              cap != null ? trans("invite.capPart", { cap: inr(cap) }) : trans("invite.noCap"),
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
              {rows.map((row) => {
                const amount = Number(row.amount) || 0;
                const card = row.item.card_total;
                const diff = card ? Math.round(((amount - card) / card) * 100) : null;
                const locked = row.item.open_proposal || isSent(row);
                const staleDraft = !locked && card != null && draftOffCard(row.item, row.amount);
                return (
                  <div key={row.item.creator_id} className={styles.rowGroup}>
                    <div className={styles.row}>
                      <span className={styles.creator}>
                        <InitialsAvatar
                          name={row.item.display_name}
                          tone={toneOf(row.item.creator_id)}
                        />
                        <span className={common.textColumn}>
                          <Link
                            to={paths.dashboard.campaignCreator(id, row.item.creator_id)}
                            className={styles.name}
                          >
                            {row.item.display_name}
                          </Link>
                          {row.item.rank != null && (
                            <span className={common.hint}>
                              {trans("invite.rankMatch", {
                                rank: row.item.rank,
                                match: percent(row.item.reciprocal_score),
                              })}
                            </span>
                          )}
                        </span>
                      </span>
                      <span>{bundleText(d.deliverables) || "–"}</span>
                      <span className={mergeClassProp(common.numeric, styles.number)}>
                        {card != null ? inr(card) : trans("invite.noCard")}
                      </span>
                      <InputGroup className={styles.amount}>
                        <InputGroupAddon>
                          <InputGroupText>₹</InputGroupText>
                        </InputGroupAddon>
                        <InputGroupInput
                          type="number"
                          min={0}
                          step={500}
                          value={row.amount}
                          onChange={(e) =>
                            update(row.item.creator_id, { amount: e.target.value, result: undefined })
                          }
                          disabled={locked}
                          aria-label={trans("invite.offerFor", { name: row.item.display_name })}
                          aria-invalid={!locked && cap != null && amount > cap}
                        />
                      </InputGroup>
                      <span className={styles.status}>
                        {row.item.open_proposal ? (
                          <Badge variant="secondary" className={styles.statusLong}>
                            {trans("invite.alreadyOpen")}
                          </Badge>
                        ) : isSent(row) ? (
                          <Badge className={common.badgeSuccess}>
                            <Check aria-hidden />
                            {trans("invite.sentBadge")}
                          </Badge>
                        ) : cap != null && amount > cap ? (
                          <Badge className={common.badgeDestructive}>
                            {trans("invite.aboveCap")}
                          </Badge>
                        ) : diff == null || !amount ? null : diff === 0 ? (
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
                    {staleDraft ? (
                      <p className={styles.draftNote} role="status">
                        <Info className={common.iconSmall} aria-hidden />
                        <span>
                          {trans("invite.draftDiffers", {
                            draft: inr(row.item.draft_amount ?? 0),
                            card: inr(card),
                          })}
                        </span>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() =>
                            update(row.item.creator_id, {
                              amount: String(Math.round(card)),
                              result: undefined,
                            })
                          }
                        >
                          {trans("invite.useCard")}
                        </Button>
                      </p>
                    ) : null}
                  </div>
                );
              })}
              <p className={styles.total}>
                <span>
                  {count === 1 ? trans("invite.committedOne") : trans("invite.committed")}
                </span>
                <span className={styles.totalValue}>
                  <span className={styles.totalAmount}>{inr(committed)}</span>
                  {budget ? (
                    <span className={common.mutedText}>
                      {trans("invite.ofBudget", { budget: inr(budget) })}
                    </span>
                  ) : null}
                </span>
              </p>
            </CardContent>
          </Card>

          {d.unknown_creator_ids.length > 0 && (
            <Alert className={common.calloutMuted}>
              <Info aria-hidden />
              <AlertTitle>
                {trans("invite.unknownTitle", { count: d.unknown_creator_ids.length })}
              </AlertTitle>
              <AlertDescription>{trans("invite.unknownBody")}</AlertDescription>
            </Alert>
          )}

          {overCap.length > 0 && cap != null && (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertTitle>
                {trans("invite.aboveCapTitle", { name: overCap[0].item.display_name })}
              </AlertTitle>
              <AlertDescription>{trans("invite.aboveCapBody", { cap: inr(cap) })}</AlertDescription>
            </Alert>
          )}

          {nudged && nudged.item.card_total != null && (
            <Alert className={styles.nudge}>
              <TriangleAlert aria-hidden />
              <AlertTitle>
                {trans("invite.nudge", {
                  name: nudged.item.display_name,
                  pct: Math.round(
                    ((nudged.item.card_total - Number(nudged.amount)) / nudged.item.card_total) *
                      100,
                  ),
                })}
              </AlertTitle>
              <AlertDescription>
                {cap != null
                  ? trans("invite.nudgeBody", { cap: inr(cap) })
                  : trans("invite.nudgeBodyNoCap")}
              </AlertDescription>
              <AlertAction>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    belowCard.forEach((r) =>
                      update(r.item.creator_id, {
                        amount: String(Math.round(r.item.card_total ?? 0)),
                      }),
                    )
                  }
                >
                  {trans("invite.offerCard")}
                </Button>
              </AlertAction>
            </Alert>
          )}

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
                        {row.item.display_name.split(/\s+/)[0]}
                      </TabsTrigger>
                    ))}
                  </TabsList>
                </Tabs>
                {currentLocked ? (
                  <Badge className={common.badgeSuccess}>
                    <Check aria-hidden />
                    {current.item.open_proposal
                      ? trans("invite.alreadyOpen")
                      : trans("invite.sentBadge")}
                  </Badge>
                ) : current.drafting ? (
                  <Badge variant="outline">
                    <Spinner aria-hidden />
                    {trans("invite.drafting")}
                  </Badge>
                ) : (
                  <Badge
                    variant="outline"
                    className={current.source === "ai" ? styles.aiBadge : undefined}
                  >
                    <WandSparkles aria-hidden />
                    {trans(`invite.draft.${current.source}`)}
                  </Badge>
                )}
              </div>
              <Textarea
                className={styles.editor}
                value={current.message}
                onChange={(e) =>
                  update(current.item.creator_id, { message: e.target.value, result: undefined })
                }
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
                    {!currentLocked && current.message === current.draft && (
                      <strong className={styles.untouched}>{trans("invite.untouched")} </strong>
                    )}
                    {trans("invite.editHint")}
                  </span>
                </span>
                {aiOn && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void draftFor(current.item.creator_id, true)}
                    disabled={current.drafting || currentLocked}
                  >
                    {current.drafting ? (
                      <Spinner data-icon="inline-start" />
                    ) : (
                      <RefreshCw data-icon="inline-start" />
                    )}
                    {trans("invite.regenerate")}
                  </Button>
                )}
              </div>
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
              {done ? (
                <>
                  <Alert className={common.calloutMuted}>
                    <Check aria-hidden />
                    <AlertTitle>{trans("invite.doneTitle")}</AlertTitle>
                    <AlertDescription>{trans("invite.doneBody")}</AlertDescription>
                  </Alert>
                  <Link
                    to={paths.dashboard.campaignRecommendations(id)}
                    className={buttonVariants({ variant: "outline" })}
                  >
                    <ArrowLeft data-icon="inline-start" />
                    {trans("invite.backToList")}
                  </Link>
                </>
              ) : (
                <>
                  <p className={styles.invitations}>
                    <span className={styles.avatars} aria-hidden>
                      {sendable.slice(0, 4).map((r) => (
                        <InitialsAvatar
                          key={r.item.creator_id}
                          name={r.item.display_name}
                          tone={toneOf(r.item.creator_id)}
                        />
                      ))}
                    </span>
                    <span className={styles.invitationsText}>
                      {count === 1
                        ? trans("invite.invitationsOne")
                        : trans("invite.invitations", { count })}
                    </span>
                    <span className={styles.totalSmall}>{inr(committed)}</span>
                  </p>
                  {budget && count ? (
                    <>
                      <span className={styles.budgetBar} aria-hidden>
                        <span
                          className={styles.budgetFill}
                          style={{
                            width: `${Math.min(100, Math.round((committed / budget) * 100))}%`,
                          }}
                        />
                      </span>
                      <p className={common.hint}>
                        {trans(count === 1 ? "invite.budgetLineOne" : "invite.budgetLine", {
                          share: Math.round((committed / budget) * 100),
                          left: inr(Math.max(0, budget - committed)),
                        })}
                      </p>
                    </>
                  ) : null}
                  {!d.published && (
                    <Alert className={common.calloutMuted}>
                      <AlertTitle>{trans("invite.unpublishedTitle")}</AlertTitle>
                      <AlertDescription>{trans("invite.unpublishedBody")}</AlertDescription>
                    </Alert>
                  )}
                  {!count && !sentCount && (
                    <Alert className={common.calloutMuted}>
                      <AlertTitle>{trans("invite.allOpenTitle")}</AlertTitle>
                      <AlertDescription>{trans("invite.allOpenBody")}</AlertDescription>
                    </Alert>
                  )}
                  <Button
                    type="button"
                    size="lg"
                    onClick={() => void submit.execute("SUBMITTED")}
                    disabled={
                      busy ||
                      !d.published ||
                      count === 0 ||
                      overCap.length > 0 ||
                      missing.length > 0
                    }
                  >
                    {submit.isLoading ? (
                      <Spinner data-icon="inline-start" />
                    ) : (
                      <Send data-icon="inline-start" />
                    )}
                    {count === 1 ? trans("invite.sendOne") : trans("invite.send", { count })}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={() => void submit.execute("DRAFT")}
                    disabled={busy || count === 0 || overCap.length > 0}
                  >
                    {trans("invite.saveDraft")}
                  </Button>
                  {drafting && <p className={common.hint}>{trans("invite.waitingForDrafts")}</p>}
                  {missing.length > 0 && d.published && count > 0 && (
                    <p className={common.hint}>
                      {trans("invite.amountNeeded", { name: missing[0].item.display_name })}
                    </p>
                  )}
                </>
              )}
              {(sentCount > 0 || savedCount > 0 || failed.length > 0) && (
                <div className={styles.result} role="status">
                  {sentCount > 0 && (
                    <Badge className={common.badgeSuccess}>
                      {sentCount === 1
                        ? trans("invite.sentOne")
                        : trans("invite.sent", { count: sentCount })}
                    </Badge>
                  )}
                  {savedCount > 0 && (
                    <Badge variant="secondary">
                      {savedCount === 1
                        ? trans("invite.savedOne")
                        : trans("invite.saved", { count: savedCount })}
                    </Badge>
                  )}
                  {failed.map((r) => (
                    <span key={r.item.creator_id} className={styles.failure}>
                      {trans("invite.failed", {
                        name: r.item.display_name,
                        error: r.result && !r.result.ok ? r.result.error : "",
                      })}
                    </span>
                  ))}
                </div>
              )}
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

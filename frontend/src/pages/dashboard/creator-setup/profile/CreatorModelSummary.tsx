import { Clock, Info, Plus, Undo2, X } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";

import { ErrorScreen } from "@/components/ErrorScreen";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { platformName } from "@/features/creators/setup/catalog";
import { formatDateTime } from "@/features/creators/setup/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import type { TranslationKey } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import type { SocialAccount } from "@/services/Creators/types";
import { taxonomyService } from "@/services/Taxonomy/taxonomyService";
import type { ContentEdits, ContentSummary, CreatorContentAnalysis } from "@/types/creatorAnalysis";
import { taxonomyNames, type TaxonomyKind } from "@/types/taxonomy";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { ShareBar } from "../ShareBar";

import { AddLabelDialog } from "./AddLabelDialog";
import { editAfter, NO_EDITS, NOT_PICKABLE } from "./contentEdits";
import { TopPosts } from "./TopPosts";

import styles from "./CreatorModelSummary.module.scss";

// The worker runs as a scheduled job (about every 5 minutes), so a slower poll is enough.
const POLL_MS = 15000;
// A request nobody has picked up after this long is shown as queued, not as "analysing".
const QUEUED_AFTER_MS = 5 * 60 * 1000;
/** Compact mode (B13) shows the top few areas and languages. */
const COMPACT_ROWS = 3;

// Until GET /taxonomy answers (or for an id it does not know), show the id readably.
function readable(id: string) {
  return id.replace(/__/g, " › ").replace(/_/g, " ");
}

function Shares({
  title,
  empty,
  rows,
}: {
  title: TranslationKey;
  empty: TranslationKey;
  rows: { id: string; label: string; share: number }[];
}) {
  return (
    <section className={styles.outputGroup}>
      <h3 className={styles.groupHeading}>{trans(title)}</h3>
      {rows.length ? (
        rows.map((row) => <ShareBar key={row.id} label={row.label} share={row.share} />)
      ) : (
        <p className={styles.note}>{trans(empty)}</p>
      )}
    </section>
  );
}

/** "From 42 posts (30 Instagram, 12 YouTube) · 38 read · 4 too short to tell · updated …". */
function postsLine(summary: ContentSummary, accounts: SocialAccount[] | undefined) {
  const counted = (accounts ?? []).filter((account) => account.content_items_count > 0);
  const sum = counted.reduce((total, account) => total + account.content_items_count, 0);
  // The split is shown only when the accounts' post counts add up to the summary's total.
  const split =
    counted.length > 1 && sum === summary.posts.total
      ? trans("creatorModelSummary.platformSplit", {
          split: counted
            .map((account) => `${account.content_items_count} ${platformName(account.platform)}`)
            .join(", "),
        })
      : "";
  return trans("creatorModelSummary.postsLine", {
    total: summary.posts.total,
    split,
    read: summary.posts.completed,
    gated: summary.posts.gated,
    date: formatDateTime(summary.computed_at),
  });
}

export function CreatorModelSummary({
  creatorId,
  accounts,
  compact = false,
  footer,
  onProfileFieldsChanged,
}: {
  creatorId: string;
  /** The creator's connected accounts, for the per-platform post split. */
  accounts?: SocialAccount[];
  /** B13 "Content insights" card: areas and languages only, "Sync now" when out of date. */
  compact?: boolean;
  /** Extra content at the end of the card (B13 links). */
  footer?: ReactNode;
  /**
   * The server may have changed "What you create about" / "Topics you actually cover": a
   * category was added or removed on the graph, or a model run finished and filled them.
   */
  onProfileFieldsChanged?: () => void;
}) {
  // The answer to the latest edit, shown until the next read of the summary replaces it.
  const [edited, setEdited] = useState<CreatorContentAnalysis | null>(null);
  const [dialog, setDialog] = useState(false);
  const lastStatus = useRef<string | undefined>(undefined);
  const request = useApi((signal) => creatorService.getAnalysis(signal, creatorId), {
    onSuccess: (answer) => {
      setEdited(null);
      // A run just finished: the models filled the profile fields on the server.
      const was = lastStatus.current;
      if ((was === "pending" || was === "stale") && answer.status === "ready") {
        onProfileFieldsChanged?.();
      }
      lastStatus.current = answer.status;
    },
  });
  const saveEdits = useApi(
    (signal, body: ContentEdits) => creatorService.saveAnalysisEdits(signal, creatorId, body),
    {
      onSuccess: (answer) => {
        setEdited(answer);
        setDialog(false);
        onProfileFieldsChanged?.();
      },
    },
  );
  const taxonomy = useApi((signal) => taxonomyService.get(signal), { immediate: true });
  const names = useMemo(() => taxonomyNames(taxonomy.data), [taxonomy.data]);
  const { execute, reset } = request;
  // Ask the worker to analyse the posts; the answer is re-read right away to show the request.
  const runRequest = useApi((signal) => creatorService.requestAnalysis(signal, creatorId), {
    onSuccess: () => void execute(),
  });
  const requestRun = runRequest.execute;
  const requestedFor = useRef<string | null>(null);
  useEffect(() => {
    reset();
    void execute();
  }, [creatorId, execute, reset]);
  const data = edited?.creator_id === creatorId ? edited : request.data;
  const status = data?.status;
  const run = data?.run ?? null;
  const runOpen = Boolean(run && !run.completed_at);
  // The analyser runs as a separate worker; when it is not running the request just waits.
  const queued = runOpen && run !== null && Date.now() - new Date(run.requested_at).getTime() > QUEUED_AFTER_MS;
  const outdated = status === "pending" || status === "stale";
  // Nothing to analyse: the run request (or the last run) found no posts. No polling then.
  const askedNoPosts =
    runRequest.data?.creator_id === creatorId && runRequest.data.status === "no_posts";
  const noPosts = outdated && !runOpen && (askedNoPosts || run?.outcome === "no_posts");
  // Arriving on this step with posts nobody has analysed yet asks for a run, once per creator.
  useEffect(() => {
    if (!outdated || runOpen || requestedFor.current === creatorId) return;
    requestedFor.current = creatorId;
    void requestRun();
  }, [outdated, runOpen, creatorId, requestRun]);
  // While a run is open, or the summary is behind the posts with no finished run, re-read.
  useEffect(() => {
    if (request.error || !outdated || noPosts || (run && !runOpen)) return;
    const timer = window.setInterval(() => void execute(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [outdated, noPosts, run, runOpen, request.error, execute]);
  const categoryOptions = useMemo(
    () =>
      (taxonomy.data?.terms ?? [])
        .filter((t) => t.kind === "category" && t.selectable && !NOT_PICKABLE.has(t.term_id))
        .sort((a, b) => a.sort_order - b.sort_order),
    [taxonomy.data],
  );
  if (status === "disabled") return null;

  const summary = data?.summary;
  const models = data?.models ?? [];
  const edits = data?.edits ?? NO_EDITS;
  const editable = !compact && Boolean(summary);
  const change = (action: "add" | "remove", id: string) =>
    void saveEdits.execute(editAfter(edits, action, id));
  const runFailed = outdated && !runOpen && run?.outcome === "failed";
  const preview = models.some((model) => model.status === "candidate");
  // The analysis as a whole: false while any model is a candidate or there are too few posts.
  const notForMatching = data ? !data.usable_for_matching : false;
  const label = (kind: TaxonomyKind, id: string) => names[kind]?.[id] ?? readable(id);

  // "Food & cooking · 16 posts ▬▬ 42%": the content areas, with their post counts.
  const areaRows = summary
    ? summary.content_areas.map((id) => {
        const share = summary.category_shares[id] ?? 0;
        const byCreator = summary.category_sources?.[id] === "creator";
        // A category the creator added has no posts behind it yet.
        const posts = byCreator ? 0 : Math.round(share * summary.posts.completed);
        return {
          id,
          share,
          posts,
          label: byCreator
            ? trans("creatorModelSummary.edit.addedByYou", { name: label("category", id) })
            : trans("creatorModelSummary.areaLabel", { name: label("category", id), posts }),
        };
      })
    : [];
  const belowRule = summary
    ? Math.max(0, summary.posts.completed - areaRows.reduce((total, row) => total + row.posts, 0))
    : 0;
  const languageRows = summary
    ? Object.entries(summary.language_shares)
        .sort(([, a], [, b]) => b - a)
        .map(([id, share]) => ({ id, share, label: label("language", id) }))
    : [];
  // Largest first; a mix the summary does not have (null: stored before it was summarised) is hidden.
  const mixRows = (shares: Record<string, number> | null | undefined, kind: TaxonomyKind) =>
    shares
      ? Object.entries(shares)
          .filter(([, share]) => share > 0)
          .sort(([, a], [, b]) => b - a)
          .map(([id, share]) => ({ id, share, label: label(kind, id) }))
      : null;
  const subcategoryRows = summary ? mixRows(summary.subcategory_shares, "subcategory") : null;
  const topicRows = summary
    ? summary.top_subject_tags.map(({ id, share }) => ({ id, share, label: label("subject_tag", id) }))
    : [];
  const formatRows = summary ? mixRows(summary.format_shares, "editorial_format") : null;
  const intentRows = summary ? mixRows(summary.intent_shares, "intent") : null;
  const shownAreas = new Set(summary?.content_areas ?? []);
  // Output02's whole mix, organic included, largest first.
  const commercialRows = summary
    ? Object.entries(summary.commercial_shares)
        .filter(([, share]) => share > 0)
        .sort(([, a], [, b]) => b - a)
        .map(([id, share]) => ({ id, share, label: label("commercial_intent", id) }))
    : [];

  return (
    <Card className={mergeClassProp(styles.root, compact && styles.rootCompact)}>
      <CardHeader className={styles.header}>
        <CardTitle className={common.cardTitle}>
          <h2>
            {trans(compact ? "creatorModelSummary.compactTitle" : "creatorModelSummary.areas")}
          </h2>
        </CardTitle>
        {(preview || notForMatching) && data && (
          <div className={styles.badges}>
            {preview && (
              <Badge className={common.badgeWarning}>{trans("creatorModelSummary.previewBadge")}</Badge>
            )}
            {notForMatching && (
              <Badge variant="secondary">{trans("creatorModelSummary.notForMatching")}</Badge>
            )}
          </div>
        )}
        {summary && <CardDescription>{postsLine(summary, accounts)}</CardDescription>}
      </CardHeader>
      <CardContent className={styles.body}>
        {!compact && <p className={styles.note}>{trans("creatorModelSummary.note")}</p>}
        {request.error ? (
          <ErrorScreen error={request.error} onRetry={() => void execute()} />
        ) : !data ? (
          <Skeleton className={styles.loading} />
        ) : (
          <>
            {runOpen && !queued && (
              <p role="status" className={styles.analysing}>
                <Spinner aria-hidden />
                {trans("creatorModelSummary.analysing")}
              </p>
            )}
            {queued && (
              <p role="status" className={styles.analysing}>
                <Clock aria-hidden className={mergeClassProp(common.icon, common.iconMuted)} />
                {trans("creatorModelSummary.queued")}
              </p>
            )}
            {runFailed && <p role="status">{trans("creatorModelSummary.runFailed")}</p>}
            {noPosts && !summary && (
              <Alert className={common.calloutMuted} role="status">
                <Info aria-hidden />
                <AlertTitle>{trans("creatorModelSummary.noPostsTitle")}</AlertTitle>
                <AlertDescription>{trans("creatorModelSummary.noPostsBody")}</AlertDescription>
              </Alert>
            )}
            {status === "pending" && !runOpen && !runFailed && !noPosts && (
              <p role="status">{trans("creatorModelSummary.pending")}</p>
            )}
            {status === "stale" &&
              !runOpen &&
              (data.stale_reasons.length
                ? data.stale_reasons
                : (["correction_not_applied"] as const)
              ).map((reason) => (
                <p key={reason} role="status" className={compact ? styles.staleBanner : undefined}>
                  {trans(`creatorModelSummary.stale.${reason}`)}
                </p>
              ))}
            {summary && (
              <>
                {!summary.sufficient_support && (
                  <Alert className={common.calloutMuted}>
                    <AlertDescription>{trans("creatorModelSummary.fewPosts")}</AlertDescription>
                  </Alert>
                )}
                <div className={styles.mixes}>
                  <section className={styles.outputGroup}>
                    <h3 className={styles.groupHeading}>
                      {trans(compact ? "creatorModelSummary.compactAreas" : "creatorModelSummary.contentGroup")}
                    </h3>
                    {areaRows.length ? (
                      (compact ? areaRows.slice(0, COMPACT_ROWS) : areaRows).map((row) =>
                        editable ? (
                          <div key={row.id} className={styles.editableRow}>
                            <ShareBar label={row.label} share={row.share} />
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon-sm"
                              className={styles.removeButton}
                              disabled={saveEdits.isLoading}
                              aria-label={trans("creatorModelSummary.edit.remove", {
                                name: label("category", row.id),
                              })}
                              onClick={() => change("remove", row.id)}
                            >
                              <X aria-hidden />
                            </Button>
                          </div>
                        ) : (
                          <ShareBar key={row.id} label={row.label} share={row.share} />
                        ),
                      )
                    ) : (
                      <p className={styles.note}>{trans("creatorModelSummary.noAreas")}</p>
                    )}
                    {editable && (
                      <>
                        {edits.removed_categories.length > 0 && (
                          <div className={styles.removedLine}>
                            <span className={styles.note}>
                              {trans("creatorModelSummary.edit.removed")}
                            </span>
                            {edits.removed_categories.map((id) => (
                              <Button
                                key={id}
                                type="button"
                                variant="outline"
                                size="sm"
                                disabled={saveEdits.isLoading}
                                onClick={() => change("add", id)}
                              >
                                <Undo2 aria-hidden />
                                {trans("creatorModelSummary.edit.putBack", {
                                  name: label("category", id),
                                })}
                              </Button>
                            ))}
                          </div>
                        )}
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          className={styles.addButton}
                          disabled={saveEdits.isLoading}
                          onClick={() => setDialog(true)}
                        >
                          <Plus aria-hidden />
                          {trans("creatorModelSummary.edit.addCategory")}
                        </Button>
                        <p className={styles.note}>{trans("creatorModelSummary.edit.note")}</p>
                        {saveEdits.error && !dialog && (
                          <Alert variant="destructive">
                            <AlertDescription>
                              {trans("creatorModelSummary.edit.failed")}
                            </AlertDescription>
                          </Alert>
                        )}
                      </>
                    )}
                    {!compact && (
                      <p className={styles.note}>
                        {belowRule === 1
                          ? trans("creatorModelSummary.areaRuleOne")
                          : trans("creatorModelSummary.areaRule", { below: belowRule })}
                      </p>
                    )}
                  </section>
                  <div className={styles.stackedMixes}>
                    <Shares
                      title="creatorModelSummary.languageGroup"
                      empty="creatorModelSummary.noLanguages"
                      rows={compact ? languageRows.slice(0, COMPACT_ROWS) : languageRows}
                    />
                    {!compact && (
                      <Shares
                        title="creatorModelSummary.commercialGroup"
                        empty="creatorModelSummary.noCommercial"
                        rows={commercialRows}
                      />
                    )}
                  </div>
                </div>
                {!compact && (
                  <div className={styles.mixes}>
                    <div className={styles.stackedMixes}>
                      {subcategoryRows && (
                        <Shares
                          title="creatorModelSummary.subcategoryGroup"
                          empty="creatorModelSummary.noSubcategories"
                          rows={subcategoryRows}
                        />
                      )}
                      <Shares
                        title="creatorModelSummary.topicGroup"
                        empty="creatorModelSummary.noTopics"
                        rows={topicRows}
                      />
                    </div>
                    <div className={styles.stackedMixes}>
                      {formatRows && (
                        <Shares
                          title="creatorModelSummary.formatGroup"
                          empty="creatorModelSummary.noFormats"
                          rows={formatRows}
                        />
                      )}
                      {intentRows && (
                        <Shares
                          title="creatorModelSummary.intentGroup"
                          empty="creatorModelSummary.noIntents"
                          rows={intentRows}
                        />
                      )}
                    </div>
                  </div>
                )}
                {!compact && summary.sponsored_share != null && (
                  <p className={mergeClassProp(styles.note, styles.sponsored)}>
                    {trans("creatorModelSummary.sponsored", {
                      percent: Math.round(summary.sponsored_share * 100),
                    })}
                  </p>
                )}
              </>
            )}
            {!compact && <TopPosts posts={data.top_posts ?? []} />}
          </>
        )}
        {!compact && <p className={styles.note}>{trans("creatorModelSummary.denominator")}</p>}
        <div className={styles.actions}>
          {/* Compact (B13): "Sync now" only when the summary is behind the posts. */}
          {(!compact || (outdated && !runOpen)) && (
            <Button
              type="button"
              variant="outline"
              size={compact ? "sm" : "default"}
              disabled={request.isLoading || runRequest.isLoading}
              onClick={() => void (outdated && !runOpen ? requestRun() : execute())}
            >
              {trans(compact ? "creatorModelSummary.syncNow" : "creatorModelSummary.refresh")}
            </Button>
          )}
          {footer}
        </div>
        {editable && (
          <AddLabelDialog
            open={dialog}
            options={categoryOptions
              .filter((t) => !shownAreas.has(t.term_id))
              .map((t) => ({ id: t.term_id, name: t.name }))}
            saving={saveEdits.isLoading}
            failed={Boolean(saveEdits.error)}
            onClose={() => setDialog(false)}
            onAdd={(id) => change("add", id)}
          />
        )}
      </CardContent>
    </Card>
  );
}

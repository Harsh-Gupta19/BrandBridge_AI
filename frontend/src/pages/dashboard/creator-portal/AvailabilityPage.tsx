import {
  addMonths,
  eachDayOfInterval,
  endOfMonth,
  format,
  getISODay,
  startOfMonth,
} from "date-fns";
import {
  CalendarDays,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Info,
  Plus,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { toIsoDate } from "@/features/creators/setup/availability";
import { formatShortDate } from "@/features/creators/setup/format";
import { useApi } from "@/hooks/useApi";
import { Trans, trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import {
  AvailabilityStatus,
  CreatorSetupStep,
  type AvailabilityRange,
} from "@/services/Creators/types";
import { proposalService } from "@/services/Proposals/proposalService";
import type { CollaborationSummary } from "@/services/Proposals/types";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { OpportunityItem } from "@/services/Recommendations/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { initials, percent } from "../campaigns/discovery/format";
import styles from "./AvailabilityPage.module.scss";

/** How many open campaigns to check a new block against. */
const FEED_SIZE = 50;
const SIGNED = ["ACTIVE", "IN_PRODUCTION", "IN_REVIEW"] as const;
const WEEKDAYS = ["M", "T", "W", "T", "F", "S", "S"];

/** A range on the page: what is saved plus the rows added here and not saved yet. */
interface DraftRange extends AvailabilityRange {
  key: string;
  isNew: boolean;
}

function toDrafts(ranges: AvailabilityRange[]): DraftRange[] {
  return [...ranges]
    .sort((a, b) => a.start_date.localeCompare(b.start_date))
    .map((r, i) => ({ ...r, key: `saved-${i}`, isNew: false }));
}

function toWrite(ranges: DraftRange[]): AvailabilityRange[] {
  return ranges.map(({ start_date, end_date, status, notes }) => ({
    start_date,
    end_date,
    status,
    notes: notes?.trim() ? notes.trim() : null,
  }));
}

function rangeText(start: string, end: string) {
  return start === end
    ? formatShortDate(start)
    : `${formatShortDate(start)} – ${formatShortDate(end)}`;
}

/** Mirrors the backend availability rule (R7): a block takes a campaign away when it covers
 * all of the campaign's dates. */
function blockCovers(block: AvailabilityRange, item: OpportunityItem) {
  const { starts_on, ends_on } = item.campaign;
  if (!starts_on || !ends_on) return false;
  return block.start_date <= starts_on && block.end_date >= ends_on;
}

function overlaps(block: AvailabilityRange, start: string | null, end: string | null) {
  if (!start && !end) return false;
  return block.start_date <= (end ?? start!) && block.end_date >= (start ?? end!);
}

// B14 · Availability: block the dates I can't work and see which open campaigns a new block
// would take away before saving it.
export function AvailabilityPage() {
  const profile = useApi(creatorService.getMine, { immediate: true });
  const feed = useApi((signal) => recommendationService.opportunities(signal, FEED_SIZE), {
    immediate: true,
  });
  const board = useApi((signal) => proposalService.board(signal), { immediate: true });

  const [drafts, setDrafts] = useState<DraftRange[] | null>(null);
  const [month, setMonth] = useState(() => startOfMonth(new Date()));
  const [pickStart, setPickStart] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  // Ranges that have ended are ignored by matching; they stay out of the way until asked for.
  const [showPast, setShowPast] = useState(false);

  const save = useApi(
    (signal, creatorId: string, ranges: AvailabilityRange[]) =>
      creatorService.update(signal, creatorId, {
        setup_step: CreatorSetupStep.RatesAvailability,
        availability: ranges,
      }),
    {
      onSuccess: (saved) => {
        setDrafts(toDrafts(saved.availability));
        toast.success(trans("availabilityPage.saved"));
        void feed.execute();
      },
    },
  );

  const p = profile.data;
  useEffect(() => {
    if (p && drafts === null) setDrafts(toDrafts(p.availability));
  }, [p, drafts]);

  const today = toIsoDate(new Date());
  const rows = useMemo(() => drafts ?? [], [drafts]);
  const savedRanges = useMemo(() => toWrite(toDrafts(p?.availability ?? [])), [p]);
  const dirty = JSON.stringify(toWrite(rows)) !== JSON.stringify(savedRanges);
  const pastCount = rows.filter((r) => r.end_date < today).length;

  // New blocks that still matter: added here, not yet saved, and not wholly in the past.
  const newBlocks = rows.filter(
    (r) => r.isNew && r.status === AvailabilityStatus.Unavailable && r.end_date >= today,
  );
  const wouldStop = (feed.data?.items ?? [])
    .filter((item) => newBlocks.some((b) => blockCovers(b, item)))
    .sort((a, b) => (b.scores.reciprocal ?? 0) - (a.scores.reciprocal ?? 0));
  const signed: CollaborationSummary[] = board.data
    ? SIGNED.flatMap((status) => board.data?.columns[status] ?? [])
    : [];
  const clashes = signed.filter((c) => newBlocks.some((b) => overlaps(b, c.starts_on, c.ends_on)));

  if (profile.error)
    return <ErrorScreen error={profile.error} onRetry={() => void profile.execute()} />;
  if ((profile.isLoading && profile.response === undefined) || (p && drafts === null))
    return <PageLoader />;
  if (!p) {
    return (
      <ErrorScreen
        title={trans("myProfilePage.noneTitle")}
        message={trans("myProfilePage.noneBody")}
        error={new Error(trans("myProfilePage.noneTitle"))}
      />
    );
  }

  const pickDay = (iso: string) => {
    if (!pickStart) {
      setPickStart(iso);
      setPicking(true);
      return;
    }
    const [start, end] = pickStart <= iso ? [pickStart, iso] : [iso, pickStart];
    setDrafts([
      ...rows,
      {
        start_date: start,
        end_date: end,
        status: AvailabilityStatus.Unavailable,
        notes: null,
        key: `new-${Date.now()}`,
        isNew: true,
      },
    ]);
    setPickStart(null);
    setPicking(false);
  };
  const updateRow = (key: string, change: Partial<DraftRange>) =>
    setDrafts(rows.map((r) => (r.key === key ? { ...r, ...change } : r)));
  const removeRow = (key: string) => setDrafts(rows.filter((r) => r.key !== key));
  const cancel = () => {
    setDrafts(toDrafts(p.availability));
    setPickStart(null);
    setPicking(false);
  };

  const draftDates = newBlocks.map((b) => rangeText(b.start_date, b.end_date)).join(", ");
  const best = wouldStop[0];

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.stackSmall}>
          <Breadcrumb
            items={[
              { label: trans("availabilityPage.crumbProfile"), to: paths.dashboard.myProfile },
              { label: trans("availabilityPage.crumbAvailability") },
            ]}
          />
          <h1 className={common.pageTitle}>{trans("availabilityPage.title")}</h1>
          <p className={common.pageDescription}>
            {p.preferences.is_paused
              ? trans("availabilityPage.paused")
              : trans("availabilityPage.description")}
          </p>
        </div>
        <div className={common.row}>
          <Button variant="ghost" onClick={cancel} disabled={!dirty || save.isLoading}>
            {trans("availabilityPage.cancel")}
          </Button>
          <Button
            onClick={() => void save.execute(p.id, toWrite(rows))}
            disabled={!dirty || clashes.length > 0 || save.isLoading}
          >
            {save.isLoading ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <Check data-icon="inline-start" />
            )}
            {trans("availabilityPage.save")}
          </Button>
        </div>
      </header>

      {save.error ? (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertDescription>{save.error.message}</AlertDescription>
        </Alert>
      ) : null}

      <div className={styles.columns}>
        <div className={styles.main}>
          <Card className={common.cardCompact}>
            <CardHeader className={styles.cardHead}>
              <CardTitle className={common.cardTitleWithIcon}>
                <CalendarDays className={common.iconMuted} aria-hidden />
                {`${format(month, "MMMM")} – ${format(addMonths(month, 1), "MMMM yyyy")}`}
              </CardTitle>
              <div className={common.row}>
                <Button
                  variant="outline"
                  size="icon-sm"
                  aria-label={trans("availabilityPage.calendar.prev")}
                  onClick={() => setMonth(addMonths(month, -1))}
                >
                  <ChevronLeft />
                </Button>
                <Button
                  variant="outline"
                  size="icon-sm"
                  aria-label={trans("availabilityPage.calendar.next")}
                  onClick={() => setMonth(addMonths(month, 1))}
                >
                  <ChevronRight />
                </Button>
              </div>
            </CardHeader>
            <CardContent className={common.stack}>
              <div className={styles.months}>
                {[month, addMonths(month, 1)].map((m) => (
                  <MonthGrid
                    key={m.toISOString()}
                    month={m}
                    ranges={rows}
                    today={today}
                    pickStart={pickStart}
                    onPick={pickDay}
                  />
                ))}
              </div>
              <div className={styles.legend}>
                <span className={styles.legendItem}>
                  <span className={mergeClassProp(styles.swatch, styles.swatchAvailable)} />
                  {trans("availabilityPage.calendar.available")}
                </span>
                <span className={styles.legendItem}>
                  <span className={mergeClassProp(styles.swatch, styles.swatchBlocked)} />
                  {trans("availabilityPage.calendar.blocked")}
                </span>
                <span className={styles.legendItem}>
                  <span className={mergeClassProp(styles.swatch, styles.swatchToday)} />
                  {trans("availabilityPage.calendar.today")}
                </span>
              </div>
              {picking ? (
                <p className={mergeClassProp(common.hint, styles.pickHint)}>
                  {trans(
                    pickStart
                      ? "availabilityPage.calendar.pickEnd"
                      : "availabilityPage.calendar.pickStart",
                  )}
                </p>
              ) : null}
            </CardContent>
          </Card>

          {clashes.length ? (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertTitle>{trans("availabilityPage.clash.title")}</AlertTitle>
              <AlertDescription>
                {trans("availabilityPage.clash.body", {
                  titles: clashes.map((c) => `${c.campaign.title} (${c.brand.name})`).join(", "),
                })}
              </AlertDescription>
            </Alert>
          ) : newBlocks.length ? (
            <Alert className={styles.before}>
              <TriangleAlert aria-hidden />
              <AlertTitle>{trans("availabilityPage.before.title")}</AlertTitle>
              <AlertDescription>
                {wouldStop.length ? (
                  <Trans
                    k="availabilityPage.before.body"
                    values={{
                      dates: draftDates,
                      count: wouldStop.length,
                      b: (text) => <strong>{text}</strong>,
                    }}
                  />
                ) : (
                  trans("availabilityPage.before.bodyNone", { dates: draftDates })
                )}
              </AlertDescription>
            </Alert>
          ) : null}

          <Card className={styles.rangesCard}>
            <CardHeader className={styles.rangesHead}>
              <CardTitle className={common.cardTitle}>
                {trans("availabilityPage.ranges.title")}
              </CardTitle>
            </CardHeader>
            {rows.length > (showPast ? 0 : pastCount) ? (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className={styles.firstCell}>
                      {trans("availabilityPage.ranges.dates")}
                    </TableHead>
                    <TableHead>{trans("availabilityPage.ranges.status")}</TableHead>
                    <TableHead>{trans("availabilityPage.ranges.note")}</TableHead>
                    <TableHead />
                    <TableHead />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((r) => {
                    const blocked = r.status === AvailabilityStatus.Unavailable;
                    const past = r.end_date < today;
                    if (past && !showPast) return null;
                    return (
                      <TableRow key={r.key} className={mergeClassProp(past && styles.pastRow)}>
                        <TableCell className={mergeClassProp(styles.firstCell, styles.dates)}>
                          {`${rangeText(r.start_date, r.end_date)} ${r.end_date.slice(0, 4)}`}
                        </TableCell>
                        <TableCell>
                          <Badge
                            className={blocked ? common.badgeDestructive : common.badgeSuccess}
                          >
                            {trans(
                              blocked
                                ? "availabilityPage.ranges.blocked"
                                : "availabilityPage.ranges.available",
                            )}
                          </Badge>
                        </TableCell>
                        <TableCell>
                          <Input
                            value={r.notes ?? ""}
                            maxLength={240}
                            placeholder={trans("availabilityPage.ranges.notePlaceholder")}
                            aria-label={trans("availabilityPage.ranges.note")}
                            className={styles.noteInput}
                            onChange={(event) => updateRow(r.key, { notes: event.target.value })}
                          />
                        </TableCell>
                        <TableCell>
                          {r.isNew ? (
                            <Badge className={common.badgeWarning}>
                              {trans("availabilityPage.ranges.notSaved")}
                            </Badge>
                          ) : past ? (
                            <Badge variant="secondary">
                              {trans("availabilityPage.ranges.past")}
                            </Badge>
                          ) : null}
                        </TableCell>
                        <TableCell className={styles.removeCell}>
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label={trans("availabilityPage.ranges.remove")}
                            onClick={() => removeRow(r.key)}
                          >
                            <Trash2 />
                          </Button>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            ) : (
              <p className={mergeClassProp(common.hint, styles.rangesEmpty)}>
                {trans("availabilityPage.ranges.empty")}
              </p>
            )}
            <div className={styles.rangesFoot}>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setPickStart(null);
                  setPicking(true);
                }}
              >
                <Plus data-icon="inline-start" />
                {trans("availabilityPage.ranges.add")}
              </Button>
              {pastCount ? (
                <Button variant="ghost" size="sm" onClick={() => setShowPast(!showPast)}>
                  {showPast
                    ? trans("availabilityPage.ranges.hidePast")
                    : trans("availabilityPage.ranges.showPast", { n: pastCount })}
                </Button>
              ) : null}
            </div>
          </Card>
        </div>

        <aside className={styles.rail}>
          <Card className={common.cardCompact}>
            <CardHeader className={styles.cardHead}>
              <CardTitle className={common.cardTitleWithIcon}>
                <CalendarDays className={common.iconMuted} aria-hidden />
                {trans("availabilityPage.stop.title")}
              </CardTitle>
              {newBlocks.length ? (
                <Badge className={common.badgeWarning}>{wouldStop.length}</Badge>
              ) : null}
            </CardHeader>
            <CardContent className={common.stack}>
              {!newBlocks.length ? (
                <p className={common.hint}>{trans("availabilityPage.stop.noDraft")}</p>
              ) : wouldStop.length ? (
                <>
                  <ul className={styles.stopList}>
                    {wouldStop.map((item) => (
                      <li key={item.campaign.id} className={styles.stopRow}>
                        <span className={styles.stopAvatar}>
                          {initials(item.campaign.brand_name)}
                        </span>
                        <span className={common.textColumn}>
                          <span className={styles.stopTitle}>{item.campaign.title}</span>
                          <span className={styles.stopMeta}>
                            {`${item.campaign.brand_name} · ${
                              item.campaign.starts_on && item.campaign.ends_on
                                ? rangeText(item.campaign.starts_on, item.campaign.ends_on)
                                : trans("availabilityPage.stop.noDates")
                            }`}
                          </span>
                        </span>
                        <Badge className={common.badgeDestructive}>
                          {percent(item.scores.reciprocal)}
                        </Badge>
                      </li>
                    ))}
                  </ul>
                  <p className={common.hint}>
                    {trans("availabilityPage.stop.foot")}
                    {best?.rank
                      ? ` ${trans("availabilityPage.stop.footBest", {
                          title: best.campaign.title,
                          score: percent(best.scores.reciprocal),
                          rank: best.rank,
                        })}`
                      : ""}
                  </p>
                </>
              ) : (
                <p className={common.hint}>{trans("availabilityPage.stop.none")}</p>
              )}
            </CardContent>
          </Card>

          <Card className={common.cardCompact}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Info className={common.iconMuted} aria-hidden />
                {trans("availabilityPage.how.title")}
              </CardTitle>
            </CardHeader>
            <CardContent>
              <dl className={styles.facts}>
                {(["overlap", "visible", "deals", "undo"] as const).map((key) => (
                  <div key={key} className={styles.fact}>
                    <dt className={styles.factLabel}>{trans(`availabilityPage.how.${key}`)}</dt>
                    <dd>{trans(`availabilityPage.how.${key}Body`)}</dd>
                  </div>
                ))}
              </dl>
            </CardContent>
          </Card>
        </aside>
      </div>
    </section>
  );
}

// ---- Calendar --------------------------------------------------------------------------

function dayStatus(iso: string, ranges: AvailabilityRange[]): "blocked" | "available" | "open" {
  const covering = ranges.filter((r) => r.start_date <= iso && r.end_date >= iso);
  if (covering.some((r) => r.status === AvailabilityStatus.Unavailable)) return "blocked";
  if (covering.length) return "available";
  return "open";
}

function MonthGrid({
  month,
  ranges,
  today,
  pickStart,
  onPick,
}: {
  month: Date;
  ranges: AvailabilityRange[];
  today: string;
  pickStart: string | null;
  onPick: (iso: string) => void;
}) {
  const days = eachDayOfInterval({ start: startOfMonth(month), end: endOfMonth(month) });
  const lead = getISODay(days[0]) - 1;
  return (
    <div className={styles.month}>
      <span className={styles.monthName}>{format(month, "MMMM yyyy")}</span>
      <div className={styles.grid}>
        {WEEKDAYS.map((d, i) => (
          <span key={`${d}-${i}`} className={styles.weekday}>
            {d}
          </span>
        ))}
        {Array.from({ length: lead }, (_, i) => (
          <span key={`lead-${i}`} />
        ))}
        {days.map((day) => {
          const iso = toIsoDate(day);
          const past = iso < today;
          const status = dayStatus(iso, ranges);
          return (
            <button
              key={iso}
              type="button"
              disabled={past}
              aria-pressed={pickStart === iso}
              aria-label={format(day, "d MMMM yyyy")}
              onClick={() => onPick(iso)}
              className={mergeClassProp(
                styles.day,
                status === "available" && styles.dayAvailable,
                status === "blocked" && styles.dayBlocked,
                iso === today && styles.dayToday,
                pickStart === iso && styles.dayPicked,
              )}
            >
              {format(day, "d")}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export { AvailabilityPage as Component };

import { startOfToday } from "date-fns";
import { CalendarCheck, CalendarDays, CalendarX, ChevronDown, X } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Calendar } from "@/components/ui/calendar";
import { Card, CardContent } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  applyRange,
  countDays,
  daysWithStatus,
  isUnavailableToday,
  rangeLength,
  toIsoDate,
} from "@/features/creators/setup/availability";
import { formatShortDate } from "@/features/creators/setup/format";
import { trans } from "@/i18n";
import { type AvailabilityRange, AvailabilityStatus } from "@/services/Creators/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./AvailabilityPanel.module.scss";

type AvailabilityPanelProps = {
  value: AvailabilityRange[];
  onChange: (ranges: AvailabilityRange[]) => void;
  /** On a break: dates can't be set until the break is switched off. */
  disabled?: boolean;
};

const rangeText = (range: AvailabilityRange) =>
  range.start_date === range.end_date
    ? formatShortDate(range.start_date)
    : trans("creatorSetup.availability.rangeLine", {
        start: formatShortDate(range.start_date),
        end: formatShortDate(range.end_date),
      });

// "When you're open to work": a summary row that expands into one calendar where the creator
// paints ranges as available or not available.
export function AvailabilityPanel({ value, onChange, disabled = false }: AvailabilityPanelProps) {
  const [expanded, setExpanded] = useState(false);
  // A break closes the calendar; it reopens as the creator left it once the break ends.
  const open = expanded && !disabled;
  const [mode, setMode] = useState<AvailabilityStatus>(AvailabilityStatus.Unavailable);
  const [anchor, setAnchor] = useState<Date | null>(null);
  const today = useMemo(() => startOfToday(), []);

  const available = countDays(value, AvailabilityStatus.Available);
  const unavailable = countDays(value, AvailabilityStatus.Unavailable);
  const dayCount = (count: number) =>
    count === 1
      ? trans("creatorSetup.availability.day")
      : trans("creatorSetup.availability.days", { count });

  const summary = !value.length
    ? trans("creatorSetup.availability.nothingMarked")
    : trans("creatorSetup.availability.summary", {
        available: dayCount(available),
        unavailable: dayCount(unavailable),
      });

  const onDayClick = (day: Date) => {
    if (day < today) return;
    if (!anchor) {
      setAnchor(day);
      return;
    }
    onChange(applyRange(value, anchor, day, mode));
    setAnchor(null);
  };

  return (
    <Card className={mergeClassProp(common.cardCompact, styles.root)}>
      <Collapsible open={open} onOpenChange={setExpanded} disabled={disabled}>
        <div className={styles.summary}>
          <span className={styles.summaryIcon}>
            <CalendarDays className={styles.calendarIcon} aria-hidden />
          </span>
          <div className={common.textColumn}>
            <p className={styles.title}>{trans("creatorSetup.availability.title")}</p>
            <p className={styles.status}>
              {disabled ? (
                <Badge className={common.badgeWarning}>
                  {trans("creatorSetup.availability.onBreak")}
                </Badge>
              ) : isUnavailableToday(value, today) ? (
                <Badge className={common.badgeDestructive}>
                  {trans("creatorSetup.availability.awayNow")}
                </Badge>
              ) : (
                <Badge className={common.badgeSuccess}>
                  {trans("creatorSetup.availability.openNow")}
                </Badge>
              )}
              {disabled ? trans("creatorSetup.availability.paused") : summary}
            </p>
          </div>
          <CollapsibleTrigger asChild>
            <Button
              type="button"
              variant="outline"
              aria-controls="availability-calendar"
              disabled={disabled}
            >
              <ChevronDown
                data-icon="inline-start"
                className={mergeClassProp(styles.chevron, open && styles.chevronOpen)}
              />
              {open
                ? trans("creatorSetup.availability.hide")
                : trans("creatorSetup.availability.edit")}
            </Button>
          </CollapsibleTrigger>
        </div>

        <CollapsibleContent
          id="availability-calendar"
          className={styles.calendarPanel}
        >
          <CardContent className={styles.calendarBody}>
            <p className={common.mutedText}>
              {trans("creatorSetup.availability.description")}
            </p>
            <div className={styles.toolbar}>
              <ToggleGroup
                type="single"
                variant="outline"
                spacing={0}
                value={mode}
                onValueChange={(next) => next && setMode(next as AvailabilityStatus)}
                aria-label={trans("creatorSetup.availability.modeLabel")}
              >
                <ToggleGroupItem
                  value={AvailabilityStatus.Available}
                  className={mergeClassProp(styles.mode, styles.modeAvailable)}
                >
                  <CalendarCheck aria-hidden />
                  {trans("creatorSetup.availability.markAvailable")}
                </ToggleGroupItem>
                <ToggleGroupItem
                  value={AvailabilityStatus.Unavailable}
                  className={mergeClassProp(styles.mode, styles.modeUnavailable)}
                >
                  <CalendarX aria-hidden />
                  {trans("creatorSetup.availability.markUnavailable")}
                </ToggleGroupItem>
              </ToggleGroup>
              <p className={common.hint} aria-live="polite">
                {anchor
                  ? trans("creatorSetup.availability.pickingFrom", {
                      date: formatShortDate(toIsoDate(anchor)),
                    })
                  : trans("creatorSetup.availability.instructions")}
                {anchor ? (
                  <Button type="button" variant="link" size="xs" onClick={() => setAnchor(null)}>
                    {trans("creatorSetup.availability.cancelPick")}
                  </Button>
                ) : null}
              </p>
            </div>

            <Calendar
              aria-label={trans("creatorSetup.availability.calendarLabel")}
              numberOfMonths={2}
              showOutsideDays={false}
              weekStartsOn={1}
              disabled={{ before: today }}
              onDayClick={onDayClick}
              modifiers={{
                available: daysWithStatus(value, AvailabilityStatus.Available),
                unavailable: daysWithStatus(value, AvailabilityStatus.Unavailable),
                picking: anchor ? [anchor] : [],
              }}
              modifiersClassNames={{
                available: styles.dayAvailable,
                unavailable: styles.dayUnavailable,
                picking: styles.dayPicking,
              }}
              className={styles.calendar}
              classNames={{
                root: common.fullWidth,
                months: styles.calendarMonths,
              }}
            />

            <div className={styles.legend} aria-hidden>
              <span className={styles.legendItem}>
                <span className={mergeClassProp(styles.swatch, styles.swatchAvailable)} />
                {trans("creatorSetup.availability.legendAvailable")}
              </span>
              <span className={styles.legendItem}>
                <span className={mergeClassProp(styles.swatch, styles.swatchUnavailable)} />
                {trans("creatorSetup.availability.legendUnavailable")}
              </span>
              <span className={styles.legendItem}>
                <span className={mergeClassProp(styles.swatch, styles.swatchToday)} />
                {trans("creatorSetup.availability.legendToday")}
              </span>
              <span className={styles.legendItem}>
                <span className={mergeClassProp(styles.swatch, styles.swatchPicking)} />
                {trans("creatorSetup.availability.legendPicking")}
              </span>
            </div>

            {value.length ? (
              <div className={common.stackSmall}>
                <div className={common.rowBetween}>
                  <p className={styles.rangesTitle}>
                    {trans("creatorSetup.availability.rangesTitle")}
                  </p>
                  <Button type="button" variant="ghost" size="sm" onClick={() => onChange([])}>
                    {trans("creatorSetup.availability.clearAll")}
                  </Button>
                </div>
                <ul className={styles.ranges}>
                  {value.map((range) => {
                    const text = rangeText(range);
                    const isAvailable = range.status === AvailabilityStatus.Available;
                    return (
                      <li key={`${range.start_date}-${range.status}`}>
                        <Badge
                          className={mergeClassProp(
                            common.chip,
                            isAvailable ? common.badgeSuccess : common.badgeDestructive,
                          )}
                        >
                          {isAvailable ? <CalendarCheck aria-hidden /> : <CalendarX aria-hidden />}
                          {text}
                          <span className={styles.rangeDays}>
                            · {dayCount(rangeLength(range))}
                          </span>
                          <button
                            type="button"
                            onClick={() => onChange(value.filter((entry) => entry !== range))}
                            aria-label={trans("creatorSetup.availability.removeRange", {
                              range: text,
                            })}
                            className={styles.rangeRemove}
                          >
                            <X className={common.chipRemoveIcon} aria-hidden />
                          </button>
                        </Badge>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ) : null}
          </CardContent>
        </CollapsibleContent>
      </Collapsible>
    </Card>
  );
}

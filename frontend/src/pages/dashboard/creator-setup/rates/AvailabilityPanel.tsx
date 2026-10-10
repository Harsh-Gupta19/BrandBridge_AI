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
import { cn } from "@/lib/utils";
import { type AvailabilityRange, AvailabilityStatus } from "@/services/Creators/types";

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
    <Card className="gap-0 py-0 [--card-spacing:--spacing(5)]">
      <Collapsible open={open} onOpenChange={setExpanded} disabled={disabled}>
        <div className="flex flex-wrap items-center gap-3 p-5">
          <span className="flex size-10 items-center justify-center rounded-lg bg-muted">
            <CalendarDays className="size-5 text-muted-foreground" aria-hidden />
          </span>
          <div className="grid min-w-0 flex-1 gap-0.5">
            <p className="font-heading font-semibold">{trans("creatorSetup.availability.title")}</p>
            <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              {disabled ? (
                <Badge className="bg-warning/15 text-warning">
                  {trans("creatorSetup.availability.onBreak")}
                </Badge>
              ) : isUnavailableToday(value, today) ? (
                <Badge className="bg-destructive/10 text-destructive">
                  {trans("creatorSetup.availability.awayNow")}
                </Badge>
              ) : (
                <Badge className="bg-success/15 text-success">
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
                className={cn("transition-transform duration-200", open && "rotate-180")}
              />
              {open
                ? trans("creatorSetup.availability.hide")
                : trans("creatorSetup.availability.edit")}
            </Button>
          </CollapsibleTrigger>
        </div>

        <CollapsibleContent
          id="availability-calendar"
          className="overflow-hidden data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down"
        >
          <CardContent className="grid gap-4 border-t py-5">
            <p className="text-sm text-muted-foreground">
              {trans("creatorSetup.availability.description")}
            </p>
            <div className="flex flex-wrap items-center justify-between gap-3">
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
                  className="px-3 data-[state=on]:bg-success/15 data-[state=on]:text-success"
                >
                  <CalendarCheck aria-hidden />
                  {trans("creatorSetup.availability.markAvailable")}
                </ToggleGroupItem>
                <ToggleGroupItem
                  value={AvailabilityStatus.Unavailable}
                  className="px-3 data-[state=on]:bg-destructive/10 data-[state=on]:text-destructive"
                >
                  <CalendarX aria-hidden />
                  {trans("creatorSetup.availability.markUnavailable")}
                </ToggleGroupItem>
              </ToggleGroup>
              <p className="text-xs text-muted-foreground" aria-live="polite">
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
                available: "bg-success/15 text-success font-medium",
                unavailable: "bg-destructive/10 text-destructive line-through",
                picking: "ring-2 ring-primary ring-inset",
              }}
              className="w-full rounded-lg border p-3 [--cell-size:--spacing(9)]"
              classNames={{
                root: "w-full",
                months: "flex flex-col gap-6 md:flex-row md:justify-around",
              }}
            />

            <div className="flex flex-wrap gap-4 text-xs text-muted-foreground" aria-hidden>
              <span className="flex items-center gap-1.5">
                <span className="size-3 rounded-sm bg-success/30" />
                {trans("creatorSetup.availability.legendAvailable")}
              </span>
              <span className="flex items-center gap-1.5">
                <span className="size-3 rounded-sm bg-destructive/20" />
                {trans("creatorSetup.availability.legendUnavailable")}
              </span>
              <span className="flex items-center gap-1.5">
                <span className="size-3 rounded-sm bg-muted ring-1 ring-border" />
                {trans("creatorSetup.availability.legendToday")}
              </span>
              <span className="flex items-center gap-1.5">
                <span className="size-3 rounded-sm ring-2 ring-primary" />
                {trans("creatorSetup.availability.legendPicking")}
              </span>
            </div>

            {value.length ? (
              <div className="grid gap-2">
                <div className="flex items-center justify-between">
                  <p className="text-sm font-medium">
                    {trans("creatorSetup.availability.rangesTitle")}
                  </p>
                  <Button type="button" variant="ghost" size="sm" onClick={() => onChange([])}>
                    {trans("creatorSetup.availability.clearAll")}
                  </Button>
                </div>
                <ul className="flex flex-wrap gap-2">
                  {value.map((range) => {
                    const text = rangeText(range);
                    const isAvailable = range.status === AvailabilityStatus.Available;
                    return (
                      <li key={`${range.start_date}-${range.status}`}>
                        <Badge
                          className={cn(
                            "h-7 gap-1.5 pr-1 pl-2.5 text-sm font-normal",
                            isAvailable
                              ? "bg-success/15 text-success"
                              : "bg-destructive/10 text-destructive",
                          )}
                        >
                          {isAvailable ? <CalendarCheck aria-hidden /> : <CalendarX aria-hidden />}
                          {text}
                          <span className="text-xs opacity-70">
                            · {dayCount(rangeLength(range))}
                          </span>
                          <button
                            type="button"
                            onClick={() => onChange(value.filter((entry) => entry !== range))}
                            aria-label={trans("creatorSetup.availability.removeRange", {
                              range: text,
                            })}
                            className="flex size-5 items-center justify-center rounded-full hover:bg-background/60 focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
                          >
                            <X className="size-3" aria-hidden />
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

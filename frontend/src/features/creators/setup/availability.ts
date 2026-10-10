import { addDays, differenceInCalendarDays, eachDayOfInterval, format, parseISO } from "date-fns";

import { type AvailabilityRange, AvailabilityStatus } from "@/services/Creators/types";

// Availability is edited on one calendar: a range painted "available" or "not available"
// replaces whatever those days were before. Internally we work day by day, then compress
// back into the ranges the API stores (creator_availability rows).

export const toIsoDate = (date: Date) => format(date, "yyyy-MM-dd");
export const fromIsoDate = (iso: string) => parseISO(iso);

function expand(ranges: AvailabilityRange[]) {
  const days = new Map<string, AvailabilityStatus>();
  for (const range of ranges) {
    for (const day of eachDayOfInterval({
      start: fromIsoDate(range.start_date),
      end: fromIsoDate(range.end_date),
    })) {
      days.set(toIsoDate(day), range.status);
    }
  }
  return days;
}

function compress(days: Map<string, AvailabilityStatus>): AvailabilityRange[] {
  const ranges: AvailabilityRange[] = [];
  for (const iso of [...days.keys()].sort()) {
    const status = days.get(iso)!;
    const last = ranges[ranges.length - 1];
    const follows = last && toIsoDate(addDays(fromIsoDate(last.end_date), 1)) === iso;
    if (last && follows && last.status === status) {
      last.end_date = iso;
    } else {
      ranges.push({ start_date: iso, end_date: iso, status, notes: null });
    }
  }
  return ranges;
}

/** Paints `start`–`end` (either order) with `status`, replacing what was there. */
export function applyRange(
  ranges: AvailabilityRange[],
  start: Date,
  end: Date,
  status: AvailabilityStatus,
): AvailabilityRange[] {
  const [from, to] = start <= end ? [start, end] : [end, start];
  const days = expand(ranges);
  for (const day of eachDayOfInterval({ start: from, end: to })) {
    days.set(toIsoDate(day), status);
  }
  return compress(days);
}

/** Every day of the ranges with the given status, for calendar modifiers. */
export function daysWithStatus(ranges: AvailabilityRange[], status: AvailabilityStatus): Date[] {
  return ranges
    .filter((range) => range.status === status)
    .flatMap((range) =>
      eachDayOfInterval({ start: fromIsoDate(range.start_date), end: fromIsoDate(range.end_date) }),
    );
}

export function rangeLength(range: AvailabilityRange) {
  return differenceInCalendarDays(fromIsoDate(range.end_date), fromIsoDate(range.start_date)) + 1;
}

export function countDays(ranges: AvailabilityRange[], status: AvailabilityStatus) {
  return ranges
    .filter((range) => range.status === status)
    .reduce((total, range) => total + rangeLength(range), 0);
}

export function isUnavailableToday(ranges: AvailabilityRange[], today = new Date()) {
  const iso = toIsoDate(today);
  return ranges.some(
    (range) =>
      range.status === AvailabilityStatus.Unavailable &&
      range.start_date <= iso &&
      range.end_date >= iso,
  );
}

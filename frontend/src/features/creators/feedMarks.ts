import { useCallback, useSyncExternalStore } from "react";

/** Why a creator put a campaign aside with "Not for me" (B12). */
export const HIDE_REASONS = ["pay", "dates", "topic", "brand", "other"] as const;
export type HideReason = (typeof HIDE_REASONS)[number];

/** A creator's own marks on the opportunity feed: campaigns saved for later and ones put aside. */
export interface FeedMarks {
  saved: string[];
  hidden: Record<string, HideReason>;
}

// The API has no saved / hidden campaigns yet, so the marks live in this browser only
// (localStorage, one entry per creator). They are a personal bookmark: nothing here changes
// matching or is seen by a brand. Move them to the server when an endpoint exists.
const KEY = "brandbridge.feedMarks";
const EMPTY: FeedMarks = { saved: [], hidden: {} };
const cache = new Map<string, FeedMarks>();
const listeners = new Set<() => void>();

function read(creatorId: string): FeedMarks {
  const cached = cache.get(creatorId);
  if (cached) return cached;
  let marks = EMPTY;
  try {
    const raw = window.localStorage.getItem(`${KEY}.${creatorId}`);
    const parsed = raw ? (JSON.parse(raw) as Partial<FeedMarks>) : null;
    if (parsed)
      marks = {
        saved: Array.isArray(parsed.saved) ? parsed.saved : [],
        hidden: parsed.hidden && typeof parsed.hidden === "object" ? parsed.hidden : {},
      };
  } catch {
    // Storage blocked or unreadable: the feed simply shows no marks.
  }
  cache.set(creatorId, marks);
  return marks;
}

function write(creatorId: string, marks: FeedMarks) {
  cache.set(creatorId, marks);
  try {
    window.localStorage.setItem(`${KEY}.${creatorId}`, JSON.stringify(marks));
  } catch {
    // Storage blocked: the mark lasts until the page is reloaded.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/**
 * The signed-in creator's saved and hidden campaigns. Pass the creator id once the profile has
 * loaded; until then the marks are empty and the actions do nothing.
 */
export function useFeedMarks(creatorId: string | null | undefined) {
  const marks = useSyncExternalStore(subscribe, () => (creatorId ? read(creatorId) : EMPTY));

  const toggleSaved = useCallback(
    (campaignId: string) => {
      if (!creatorId) return;
      const now = read(creatorId);
      const saved = now.saved.includes(campaignId)
        ? now.saved.filter((id) => id !== campaignId)
        : [...now.saved, campaignId];
      write(creatorId, { ...now, saved });
    },
    [creatorId],
  );

  const hide = useCallback(
    (campaignId: string, reason: HideReason) => {
      if (!creatorId) return;
      const now = read(creatorId);
      write(creatorId, { ...now, hidden: { ...now.hidden, [campaignId]: reason } });
    },
    [creatorId],
  );

  const unhide = useCallback(
    (campaignId: string) => {
      if (!creatorId) return;
      const now = read(creatorId);
      const hidden = { ...now.hidden };
      delete hidden[campaignId];
      write(creatorId, { ...now, hidden });
    },
    [creatorId],
  );

  return { marks, toggleSaved, hide, unhide };
}

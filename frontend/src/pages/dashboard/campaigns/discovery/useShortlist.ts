import { useCallback, useEffect, useState } from "react";

const key = (campaignId: string) => `brandbridge.shortlist.${campaignId}`;

function read(campaignId: string): string[] {
  if (!campaignId) return [];
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(key(campaignId)) ?? "[]");
    return Array.isArray(stored) ? stored.filter((id) => typeof id === "string") : [];
  } catch {
    return [];
  }
}

/**
 * The brand's shortlist for one campaign: the creators ticked on the ranked list (E01), kept in
 * this browser so the choice survives opening a creator (E02, E04) and coming back. Nothing is
 * sent to the server until the invitations are (E05).
 */
export function useShortlist(campaignId: string) {
  const [ids, setIds] = useState<string[]>(() => read(campaignId));

  useEffect(() => setIds(read(campaignId)), [campaignId]);

  const save = useCallback(
    (next: string[]) => {
      setIds(next);
      if (!campaignId) return;
      try {
        window.localStorage.setItem(key(campaignId), JSON.stringify(next));
      } catch {
        // Private mode or a full store: the shortlist still works for this page.
      }
    },
    [campaignId],
  );

  const toggle = useCallback(
    (creatorId: string) =>
      save(ids.includes(creatorId) ? ids.filter((id) => id !== creatorId) : [...ids, creatorId]),
    [ids, save],
  );
  const remove = useCallback(
    (creatorIds: string[]) => save(ids.filter((id) => !creatorIds.includes(id))),
    [ids, save],
  );

  return { ids, has: (creatorId: string) => ids.includes(creatorId), toggle, remove };
}

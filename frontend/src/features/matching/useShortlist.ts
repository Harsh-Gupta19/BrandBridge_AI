import { useCallback, useEffect, useState } from "react";

const key = (campaignId: string) => `brandbridge.shortlist.${campaignId}`;

function read(campaignId: string): string[] {
  if (!campaignId) return [];
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(key(campaignId)) ?? "[]");
    return Array.isArray(stored) ? stored.filter((id): id is string => typeof id === "string") : [];
  } catch {
    return [];
  }
}

/**
 * The brand's shortlist for one campaign: the creators ticked on the ranked list (E01) or
 * shortlisted from E02 / E04, kept in this browser so the choice survives moving between those
 * screens. Nothing is sent to the server until the invitations are (E05).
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
        // Private mode or a full store: the shortlist still works on this page.
      }
    },
    [campaignId],
  );

  const set = useCallback(
    (creatorId: string, on: boolean) => {
      const current = read(campaignId);
      const next = on
        ? current.includes(creatorId)
          ? current
          : [...current, creatorId]
        : current.filter((id) => id !== creatorId);
      save(next);
    },
    [campaignId, save],
  );

  const remove = useCallback(
    (creatorIds: string[]) => save(read(campaignId).filter((id) => !creatorIds.includes(id))),
    [campaignId, save],
  );

  return { ids, has: (creatorId: string) => ids.includes(creatorId), set, remove };
}

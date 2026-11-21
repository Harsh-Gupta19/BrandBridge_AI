import { create } from "zustand";

// Read marks for A06. There is no notifications table, so "read" lives in this browser only.
// One store, so the bell's dot, the bell's list and the Notifications page always agree.

const READ_KEY = "brandbridge.notifications.read";
const READ_LIMIT = 500;

function loadReadIds(): Set<string> {
  try {
    const raw = localStorage.getItem(READ_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(parsed) ? parsed.filter((v) => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

function saveReadIds(ids: Set<string>) {
  try {
    localStorage.setItem(READ_KEY, JSON.stringify([...ids].slice(-READ_LIMIT)));
  } catch {
    // Storage blocked or full: the marks last for this visit only.
  }
}

type ReadMarksState = {
  /** Ids of the notifications already opened or marked read. */
  read: Set<string>;
  markRead: (ids: string[]) => void;
};

export const useReadMarks = create<ReadMarksState>((set, get) => ({
  read: loadReadIds(),
  markRead: (ids) => {
    if (ids.every((id) => get().read.has(id))) return;
    const next = new Set(get().read);
    ids.forEach((id) => next.add(id));
    saveReadIds(next);
    set({ read: next });
  },
}));

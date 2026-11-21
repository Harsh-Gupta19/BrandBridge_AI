import { create } from "zustand";

import type { ProfileRole, RoleProfileSummary } from "./useShellStatus";

type ShellState = {
  /** Each held role's profile as the header last read it (see useShellStatus). */
  profiles: Partial<Record<ProfileRole, RoleProfileSummary>>;
};

// What the header knows about the user's profiles, for the pages that need the same facts
// (search uses the user's own brand id and profile name) without reading them again.
export const useShellStore = create<ShellState>(() => ({ profiles: {} }));

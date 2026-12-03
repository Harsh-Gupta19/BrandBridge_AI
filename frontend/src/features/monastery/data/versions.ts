import { mt } from "../strings";

/** The first snapshot of bundles v1.1 (C1 with S2); older ones show record v1 (category from A). */
export const FIRST_V11_SNAPSHOT = 12;

/** What the snapshot picker says about a version. */
export function snapshotLabel(version: number, newest: number): string {
  if (version === newest && version >= FIRST_V11_SNAPSHOT)
    return mt("app.snapshotCurrent", { version });
  if (version === FIRST_V11_SNAPSHOT - 1) return mt("app.snapshotSuperseded", { version });
  if (version < FIRST_V11_SNAPSHOT) return mt("app.snapshotOld", { version });
  return mt("app.snapshotOption", { version });
}

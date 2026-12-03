import type { ReactNode } from "react";

import { mt } from "../strings";
import common from "@/common.module.scss";

// Renders the view only when the selected snapshot has the section it reads.
export function NeedsSection({
  present,
  version,
  needs = 7,
  children,
}: {
  present: boolean;
  version: number;
  needs?: number;
  children: ReactNode;
}) {
  if (present) return <>{children}</>;
  return <p className={common.hint}>{mt("app.needs", { needs, version })}</p>;
}

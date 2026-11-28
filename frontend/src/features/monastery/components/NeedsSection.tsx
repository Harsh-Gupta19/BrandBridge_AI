import type { ReactNode } from "react";

import { mt } from "../strings";
import common from "@/common.module.scss";

// Renders the view only when the selected snapshot has the section it reads.
export function NeedsSection({
  present,
  version,
  children,
}: {
  present: boolean;
  version: number;
  children: ReactNode;
}) {
  if (present) return <>{children}</>;
  return <p className={common.hint}>{mt("app.needsV7", { version })}</p>;
}

import { Link2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { platformName } from "@/features/creators/setup/catalog";
import { trans } from "@/i18n";
import type { FieldSource } from "@/services/Creators/types";

import styles from "./SourceBadge.module.scss";

// "From Instagram": a field pre-filled from a connected account. Hidden once the creator edits it.
export function SourceBadge({ source, edited }: { source?: FieldSource; edited?: boolean }) {
  if (!source || source === "CREATOR" || edited) return null;
  return (
    <Badge variant="outline" className={styles.root}>
      <Link2 aria-hidden />
      {trans("creatorSetup.basics.fromPlatform", { platform: platformName(source) })}
    </Badge>
  );
}

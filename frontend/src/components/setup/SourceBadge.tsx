import { Link2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { platformName } from "@/features/social/platforms";
import { trans } from "@/i18n";
import { Platform } from "@/services/Social/types";

import styles from "./SourceBadge.module.scss";

const platforms = new Set<string>(Object.values(Platform));

/**
 * "From Instagram": a field filled in from a connected account. Hidden once the person edits
 * it, or when the source is the person themself ("CREATOR" / "BRAND").
 */
export function SourceBadge({ source, edited }: { source?: string | null; edited?: boolean }) {
  if (!source || !platforms.has(source) || edited) return null;
  return (
    <Badge variant="outline" className={styles.root}>
      <Link2 aria-hidden />
      {trans("social.fromPlatform", { platform: platformName(source as Platform) })}
    </Badge>
  );
}

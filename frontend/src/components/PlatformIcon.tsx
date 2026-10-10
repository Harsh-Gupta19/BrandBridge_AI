import { SiBluesky, SiInstagram, SiYoutube } from "@icons-pack/react-simple-icons";

import { trans, type TranslationKey } from "@/i18n";
import { cn } from "@/lib/utils";
import { Platform } from "@/services/Creators/types";

// The only place brand logos are drawn (see AGENTS.md, rule 4). Colours come from the
// --instagram / --youtube / --bluesky tokens so dark mode keeps working.
const marks = {
  [Platform.Instagram]: {
    Icon: SiInstagram,
    text: "text-instagram",
    tile: "bg-instagram/10",
    nameKey: "creatorSetup.platforms.instagram",
  },
  [Platform.YouTube]: {
    Icon: SiYoutube,
    text: "text-youtube",
    tile: "bg-youtube/10",
    nameKey: "creatorSetup.platforms.youtube",
  },
  [Platform.Bluesky]: {
    Icon: SiBluesky,
    text: "text-bluesky",
    tile: "bg-bluesky/10",
    nameKey: "creatorSetup.platforms.bluesky",
  },
} satisfies Record<
  Platform,
  { Icon: typeof SiInstagram; text: string; tile: string; nameKey: TranslationKey }
>;

type PlatformIconProps = {
  platform: Platform;
  /** `tile` puts the logo on a tinted rounded square, as in account rows. */
  variant?: "plain" | "tile";
  size?: "sm" | "md" | "lg";
  /** Give the logo an accessible name when nothing next to it says which platform it is. */
  labelled?: boolean;
  className?: string;
};

const iconSize = { sm: "size-3.5", md: "size-4", lg: "size-5" };
const tileSize = { sm: "size-6 rounded-md", md: "size-8 rounded-lg", lg: "size-10 rounded-lg" };

export function PlatformIcon({
  platform,
  variant = "plain",
  size = "md",
  labelled = false,
  className,
}: PlatformIconProps) {
  const { Icon, text, tile, nameKey } = marks[platform];
  const a11y = labelled
    ? { role: "img", "aria-label": trans(nameKey) }
    : { "aria-hidden": true as const };

  if (variant === "plain") {
    return <Icon className={cn(iconSize[size], "shrink-0", text, className)} {...a11y} />;
  }

  return (
    <span
      className={cn("flex shrink-0 items-center justify-center", tileSize[size], tile, className)}
      {...a11y}
    >
      <Icon className={cn(iconSize[size], text)} aria-hidden />
    </span>
  );
}

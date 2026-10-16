import { SiBluesky, SiFacebook, SiInstagram, SiYoutube } from "@icons-pack/react-simple-icons";

import { trans, type TranslationKey } from "@/i18n";
import { Platform } from "@/services/Creators/types";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./PlatformIcon.module.scss";

// The only place brand logos are drawn (see AGENTS.md, rule 4). Colours come from the
// --instagram / --youtube / --bluesky / --facebook tokens, so both themes keep working.
const marks = {
  [Platform.Instagram]: {
    Icon: SiInstagram,
    mark: styles.instagram,
    tile: styles.instagramTile,
    nameKey: "creatorSetup.platforms.instagram",
  },
  [Platform.YouTube]: {
    Icon: SiYoutube,
    mark: styles.youtube,
    tile: styles.youtubeTile,
    nameKey: "creatorSetup.platforms.youtube",
  },
  [Platform.Bluesky]: {
    Icon: SiBluesky,
    mark: styles.bluesky,
    tile: styles.blueskyTile,
    nameKey: "creatorSetup.platforms.bluesky",
  },
  [Platform.FACEBOOK]: {
    Icon: SiFacebook,
    mark: styles.facebook,
    tile: styles.facebookTile,
    nameKey: "creatorSetup.platforms.facebook",
  },
} satisfies Record<
  Platform,
  { Icon: typeof SiInstagram; mark?: string; tile?: string; nameKey: TranslationKey }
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

const iconSize = { sm: styles.iconSmall, md: styles.iconMedium, lg: styles.iconLarge };
const tileSize = { sm: styles.tileSmall, md: styles.tileMedium, lg: styles.tileLarge };

export function PlatformIcon({
  platform,
  variant = "plain",
  size = "md",
  labelled = false,
  className,
}: PlatformIconProps) {
  const { Icon, mark, tile, nameKey } = marks[platform];
  const a11y = labelled
    ? { role: "img", "aria-label": trans(nameKey) }
    : { "aria-hidden": true as const };

  if (variant === "plain") {
    return (
      <Icon className={mergeClassProp(styles.mark, iconSize[size], mark, className)} {...a11y} />
    );
  }

  return (
    <span className={mergeClassProp(styles.tile, tileSize[size], tile, className)} {...a11y}>
      <Icon className={mergeClassProp(iconSize[size], mark)} aria-hidden />
    </span>
  );
}

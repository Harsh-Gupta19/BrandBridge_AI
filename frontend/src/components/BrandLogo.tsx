import logoDark from "@/assets/logo/brandbridge-logo-dark.svg";
import logoLight from "@/assets/logo/brandbridge-logo-light.svg";
import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./BrandLogo.module.scss";

type BrandLogoProps = {
  className?: string;
};

// The BrandBridge AI logo: the gradient mark and the two-line wordmark. The artwork has a
// black wordmark for the light theme and a white one for the dark theme; the stylesheet shows
// the one that fits the theme in use.
export function BrandLogo({ className }: BrandLogoProps) {
  return (
    <span className={mergeClassProp(styles.root, className)}>
      <img
        src={logoLight}
        alt={trans("common.appName")}
        className={mergeClassProp(styles.image, styles.imageLight)}
      />
      <img src={logoDark} alt="" aria-hidden className={mergeClassProp(styles.image, styles.imageDark)} />
    </span>
  );
}

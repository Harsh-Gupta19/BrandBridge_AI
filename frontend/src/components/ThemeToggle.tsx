import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";

import { buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ThemeChoice } from "@/features/theme/theme";
import { trans, type TranslationKey } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ThemeToggle.module.scss";

const CHOICES: { value: ThemeChoice; labelKey: TranslationKey; icon: typeof Sun }[] = [
  { value: ThemeChoice.Light, labelKey: "theme.light", icon: Sun },
  { value: ThemeChoice.Dark, labelKey: "theme.dark", icon: Moon },
  { value: ThemeChoice.System, labelKey: "theme.system", icon: Monitor },
];

// Light / dark / system theme menu, shown in the dashboard header and on the sign-in pages.
export function ThemeToggle() {
  const { theme = ThemeChoice.System, setTheme } = useTheme();

  return (
    <DropdownMenu>
      {/* The trigger is styled as a button rather than wrapping <Button>: Radix needs a ref to
          place the menu, and shadcn's Button doesn't forward refs on React 18. */}
      <DropdownMenuTrigger
        className={mergeClassProp(
          buttonVariants({ variant: "ghost", size: "icon" }),
          styles.trigger,
        )}
        aria-label={trans("theme.label")}
      >
        {/* Both icons render; the theme decides which one shows. */}
        <Sun className={styles.sunIcon} aria-hidden />
        <Moon className={styles.moonIcon} aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel>{trans("theme.label")}</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={theme} onValueChange={setTheme}>
          {CHOICES.map(({ value, labelKey, icon: Icon }) => (
            <DropdownMenuRadioItem key={value} value={value}>
              <Icon aria-hidden />
              {trans(labelKey)}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

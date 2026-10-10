import { ThemeProvider as NextThemesProvider } from "next-themes";
import type { ReactNode } from "react";

import { THEME_STORAGE_KEY, ThemeChoice } from "./theme";

// Light and dark themes. The `.dark` class on <html> switches every colour token in styles.css
// (`:root` for light, `.dark` for dark), so components need no theme-specific styles.
export function ThemeProvider({ children }: { children: ReactNode }) {
  return (
    <NextThemesProvider
      attribute="class"
      defaultTheme={ThemeChoice.System}
      enableSystem
      storageKey={THEME_STORAGE_KEY}
      disableTransitionOnChange
    >
      {children}
    </NextThemesProvider>
  );
}

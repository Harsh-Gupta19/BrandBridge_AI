/** Where the chosen theme is remembered. index.html reads the same key before React starts. */
export const THEME_STORAGE_KEY = "brandbridge.theme";

export enum ThemeChoice {
  Light = "light",
  Dark = "dark",
  /** Follow the operating system setting. */
  System = "system",
}

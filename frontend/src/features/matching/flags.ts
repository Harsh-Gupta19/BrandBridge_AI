/** Matching v3.1 screens (E01–E03, E05, B11 sections, B12, B16, the A05 link and the D08 terms).
 * Off by default: the earlier screens stay exactly as they were. */
export const isMatchingV2Enabled = (): boolean =>
  import.meta.env.VITE_MATCHING_V2_ENABLED === "true";

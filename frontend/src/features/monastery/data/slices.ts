import type { SliceRow } from "./types";

const SLICE_NAMES: Record<string, string> = {
  sl_platform: "platform",
  sl_platform_provenance: "platform × provenance",
  sl_label_source: "label source",
  sl_label_batch: "test label batch",
};

/** Flatten a slice table into labelled rows ("all", then each slice value). */
export function sliceRows(table: Record<string, unknown>): { label: string; row: SliceRow }[] {
  const out: { label: string; row: SliceRow }[] = [{ label: "all", row: table.all as SliceRow }];
  for (const [col, name] of Object.entries(SLICE_NAMES)) {
    const group = table[col] as Record<string, SliceRow> | undefined;
    for (const [k, row] of Object.entries(group ?? {})) out.push({ label: `${name}: ${k}`, row });
  }
  return out;
}

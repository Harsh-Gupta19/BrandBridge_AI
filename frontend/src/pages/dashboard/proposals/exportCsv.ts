import { trans } from "@/i18n";
import type { ProposalSummary } from "@/services/Proposals/types";

import { proposalState } from "./proposalState";

function cell(value: string | number | null) {
  const text = value === null ? "" : String(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

// E06 "Export": the rows on screen as a CSV file, built in the browser from what the list
// already loaded (no extra request).
export function exportProposalsCsv(rows: ProposalSummary[]) {
  const column = (key: string) => trans(`proposals.exportColumns.${key}` as never);
  const header = [
    "campaign",
    "brand",
    "creator",
    "direction",
    "state",
    "opening",
    "amount",
    "currency",
    "match",
    "updated",
  ].map(column);
  const lines = rows.map((p) => [
    p.campaign.title,
    p.brand.name,
    p.creator.name,
    trans(`proposals.direction.${p.my_side}.${p.box}`),
    trans(`proposals.state.${proposalState(p)}`),
    p.opening_amount,
    p.amount,
    p.currency,
    p.match !== null ? Math.round(p.match * 100) / 100 : null,
    p.updated_at ?? p.created_at,
  ]);
  const csv = [header, ...lines].map((line) => line.map(cell).join(",")).join("\r\n");
  // The BOM makes spreadsheet apps read the rupee sign and names as UTF-8.
  const url = URL.createObjectURL(
    new Blob([String.fromCharCode(0xfeff), csv], { type: "text/csv;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = `${trans("proposals.exportFile")}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

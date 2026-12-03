/** Decision-log text without Markdown emphasis / code markers (the log is written in Markdown). */
export function plainText(markdown: string): string {
  return markdown.replace(/\*\*/g, "").replace(/`/g, "").replace(/\\\|/g, "|");
}

/** Phase labels in numeric order: "0–2", "3", …, "8", "8 (addendum)", "9", "10". */
export function phaseOrder(phase: string): number {
  const head = Number.parseFloat(phase);
  if (Number.isNaN(head)) return 99;
  return head + (phase.includes("addendum") ? 0.5 : 0);
}

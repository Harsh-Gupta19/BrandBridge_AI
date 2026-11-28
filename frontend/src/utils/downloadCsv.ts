// Save rows as a CSV file in the browser. Text cells are quoted; numbers are written as is.
export function downloadCsv(filename: string, head: string[], rows: (string | number | null)[][]) {
  const cell = (v: string | number | null) =>
    v === null ? "" : typeof v === "number" ? String(v) : JSON.stringify(v);
  const text = [head.join(","), ...rows.map((r) => r.map(cell).join(","))].join("\n");
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

// Render report_content.json (scripts/build_report.py) as an editable Word file.
//   node hpc/t8/docx/render_docx.js <report_content.json> <out.docx>
// Block types: title, subtitle, meta, h1, h2, p, note, bullets, table, image, code.
// Optional content.footer replaces the footer label.
// Inline **bold** and `code` are supported in text. Page: A4, 1-inch margins, Arial.
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, Table, TableRow, TableCell, ImageRun,
  WidthType, ShadingType, BorderStyle, AlignmentType, LevelFormat, Footer, PageNumber,
  TableOfContents,
} = require("docx");

const [, , input, output] = process.argv;
if (!input || !output) {
  console.error("usage: node render_docx.js <report_content.json> <out.docx>");
  process.exit(2);
}
const content = JSON.parse(fs.readFileSync(input, "utf8"));

const FONT = "Arial";
const PAGE_W = 11906, MARGIN = 1440;          // A4 width, 1 inch margins (DXA)
const CONTENT_W = PAGE_W - 2 * MARGIN;         // 9026 DXA
const BORDER = { style: BorderStyle.SINGLE, size: 4, color: "C3CBD5" };
const BORDERS = { top: BORDER, bottom: BORDER, left: BORDER, right: BORDER };

function runs(text, base0 = {}) {
  const base = { font: FONT, ...base0 };
  // **bold** and `code` inline markup -> TextRuns
  const out = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) out.push(new TextRun({ text: text.slice(last, m.index), ...base }));
    const t = m[0];
    if (t.startsWith("**")) out.push(new TextRun({ text: t.slice(2, -2), bold: true, ...base }));
    else out.push(new TextRun({ text: t.slice(1, -1), font: "Courier New", ...base, size: 18 }));
    last = m.index + t.length;
  }
  if (last < text.length) out.push(new TextRun({ text: text.slice(last), ...base }));
  return out;
}

function pngSize(file) {
  const b = fs.readFileSync(file);
  return { w: b.readUInt32BE(16), h: b.readUInt32BE(20), data: b };
}

function table(block) {
  const totalIn = block.widths.reduce((a, b) => a + b, 0);
  const widths = block.widths.map((w) => Math.floor((w / totalIn) * CONTENT_W));
  widths[widths.length - 1] += CONTENT_W - widths.reduce((a, b) => a + b, 0);
  const cell = (text, i, head) => new TableCell({
    borders: BORDERS,
    width: { size: widths[i], type: WidthType.DXA },
    shading: head ? { fill: "E4EBF2", type: ShadingType.CLEAR, color: "auto" } : undefined,
    margins: { top: 60, bottom: 60, left: 90, right: 90 },
    children: [new Paragraph({ spacing: { before: 0, after: 0 },
      children: runs(String(text ?? ""), { size: 17, bold: head || undefined }) })],
  });
  return new Table({
    width: { size: CONTENT_W, type: WidthType.DXA },
    columnWidths: widths,
    rows: [
      new TableRow({ tableHeader: true, children: block.head.map((t, i) => cell(t, i, true)) }),
      ...block.rows.map((r) => new TableRow({ children: r.map((t, i) => cell(t, i, false)) })),
    ],
  });
}

const children = [];
for (const b of content.blocks) {
  switch (b.type) {
    case "title":
      children.push(new Paragraph({ heading: HeadingLevel.TITLE, children: runs(b.text) }));
      break;
    case "subtitle":
      children.push(new Paragraph({ spacing: { after: 120 },
        children: runs(b.text, { size: 24, color: "52606D" }) }));
      break;
    case "meta":
      children.push(new Paragraph({ spacing: { after: 200 },
        children: runs(b.text, { size: 16, color: "52606D" }) }));
      children.push(new Paragraph({ children: [new TextRun({ text: "Contents", bold: true })] }));
      children.push(new TableOfContents("Contents", { hyperlink: true, headingStyleRange: "1-2" }));
      break;
    case "h1":
      children.push(new Paragraph({ heading: HeadingLevel.HEADING_1, children: runs(b.text) }));
      break;
    case "h2":
      children.push(new Paragraph({ heading: HeadingLevel.HEADING_2, children: runs(b.text) }));
      break;
    case "p":
      children.push(new Paragraph({ spacing: { after: 140 }, children: runs(b.text) }));
      break;
    case "note":
      children.push(new Paragraph({
        spacing: { before: 80, after: 160 },
        shading: { fill: "FFF6E0", type: ShadingType.CLEAR, color: "auto" },
        border: { left: { style: BorderStyle.SINGLE, size: 18, color: "F0C36D", space: 6 } },
        children: runs(b.text),
      }));
      break;
    case "bullets":
      for (const it of b.items) {
        children.push(new Paragraph({ numbering: { reference: "bullets", level: 0 },
          spacing: { after: 80 }, children: runs(it) }));
      }
      break;
    case "table":
      children.push(table(b));
      children.push(new Paragraph({ spacing: { after: 120 }, children: [] }));
      break;
    case "code": {
      // b.where: "path:line" label; b.text: the code, one Paragraph per line (no \n in runs)
      children.push(new Paragraph({ spacing: { before: 100, after: 0 }, keepNext: true,
        children: [new TextRun({ text: b.where, font: "Courier New", size: 16, bold: true,
          color: "2A6FB0" })] }));
      const lines = b.text.replace(/\s+$/, "").split("\n");
      lines.forEach((ln, i) => children.push(new Paragraph({
        spacing: { before: 0, after: i === lines.length - 1 ? 160 : 0 }, keepLines: true,
        keepNext: i < lines.length - 1,
        shading: { fill: "F3F5F8", type: ShadingType.CLEAR, color: "auto" },
        border: { left: { style: BorderStyle.SINGLE, size: 12, color: "2A6FB0", space: 6 } },
        children: [new TextRun({ text: ln.length ? ln : " ", font: "Courier New", size: 15 })],
      })));
      break;
    }
    case "image": {
      const { w, h, data } = pngSize(b.path);
      const widthPx = Math.round((b.width_in || 6.3) * 96);
      children.push(new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true,
        spacing: { before: 120, after: 60 },
        children: [new ImageRun({ type: "png", data,
          transformation: { width: widthPx, height: Math.round(widthPx * (h / w)) },
          altText: { title: path.basename(b.path), description: b.caption, name: path.basename(b.path) } })] }));
      children.push(new Paragraph({ spacing: { after: 200 },
        children: runs(b.caption, { italics: true, size: 17, color: "52606D" }) }));
      break;
    }
    default:
      throw new Error(`unknown block type ${b.type}`);
  }
}

const doc = new Document({
  creator: "BrandBridge AI team",
  title: content.title,
  styles: {
    default: { document: { run: { font: FONT, size: 21 } } },
    paragraphStyles: [
      { id: "Title", name: "Title", basedOn: "Normal", next: "Normal",
        run: { font: FONT, size: 40, bold: true, color: "1F2933" },
        paragraph: { spacing: { before: 0, after: 80 }, keepNext: true } },
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 30, bold: true, color: "1F2933" },
        paragraph: { spacing: { before: 300, after: 120 }, keepNext: true, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 25, bold: true, color: "2A6FB0" },
        paragraph: { spacing: { before: 220, after: 100 }, keepNext: true, outlineLevel: 1 } },
    ],
  },
  numbering: { config: [{ reference: "bullets", levels: [{ level: 0, format: LevelFormat.BULLET,
    text: "•", alignment: AlignmentType.LEFT,
    style: { paragraph: { indent: { left: 540, hanging: 270 } } } }] }] },
  features: { updateFields: true },
  sections: [{
    properties: { page: { size: { width: PAGE_W, height: 16838 },
      margin: { top: MARGIN, bottom: MARGIN, left: MARGIN, right: MARGIN } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.RIGHT,
      children: [new TextRun({ text: (content.footer || "BrandBridge AI · HPC Topic 8") + " · page ", size: 16, color: "52606D" }),
        new TextRun({ children: [PageNumber.CURRENT], size: 16, color: "52606D" })] })] }) },
    children,
  }],
});

Packer.toBuffer(doc).then((buf) => {
  fs.writeFileSync(output, buf);
  console.log(output);
});

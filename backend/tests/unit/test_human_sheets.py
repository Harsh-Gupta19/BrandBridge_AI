"""Rule H human sheets on synthetic data: building, hashing, blindness, mark validation, the importer, and the page
itself (in jsdom when the frontend's node modules are present)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.ml.training.human_sheets import files as fs
from app.ml.training.human_sheets import page as pg
from app.ml.training.human_sheets import sheet as sh

REPO = Path(__file__).resolve().parents[3]


def spec(sheet_id: str = "demo_v1") -> dict:
    return {
        "sheet_id": sheet_id, "title": "Demo <ratings>", "seed": "s1", "how_to": ["Rate both sides."],
        "fields": [
            {"name": "brand", "label": "Brand side", "kind": "rating", "option_labels": {"0": "no", "3": "yes"}},
            {"name": "creator", "label": "Creator side", "kind": "rating"},
            {"name": "topics", "kind": "multi", "allow_not_stated": True, "required": False,
             "options": [{"value": "a", "label": "Alpha", "group": "G1"}, {"value": "b", "label": "Beta"}]},
            {"name": "note", "kind": "text", "required": False, "max_len": 20},
        ],
        "items": [{"ref": f"secret-{i}", "blocks": [{"label": "Brief", "text": f"brief {i} </script><!-- x"}]}
                  for i in range(5)],
    }


def test_build_orders_by_seed_with_opaque_keys_and_no_refs():
    sheet, key_map = sh.build(spec())
    assert [i["key"] for i in sheet["items"]] == ["i1", "i2", "i3", "i4", "i5"]
    assert sorted(key_map.values()) == [f"secret-{i}" for i in range(5)]
    assert "secret" not in sh.canonical(sheet)
    again, _ = sh.build(spec() | {"items": list(reversed(spec()["items"]))})
    assert again == sheet and sh.sheet_hash(again) == sh.sheet_hash(sheet)
    other, _ = sh.build(spec() | {"seed": "s2"})
    assert sh.sheet_hash(other) != sh.sheet_hash(sheet)


@pytest.mark.parametrize(("change", "message"), [
    ({"fields": [{"name": "x", "kind": "slider"}]}, "unknown kind"),
    ({"fields": [{"name": "x", "kind": "single"}]}, "needs options"),
    ({"fields": [{"name": "x", "kind": "rating"}, {"name": "x", "kind": "rating"}]}, "field names repeat"),
])
def test_bad_specs_are_refused(change, message):
    with pytest.raises(sh.SheetError, match=message):
        sh.build(spec() | change)


def test_mark_validation():
    sheet, _ = sh.build(spec())
    f = {x["name"]: x for x in sheet["fields"]}
    assert sh.mark_problem(f["brand"], 2) is None
    assert sh.mark_problem(f["brand"], 4) and sh.mark_problem(f["brand"], True) and sh.mark_problem(f["brand"], "2")
    assert sh.mark_problem(f["brand"], "not_stated") == "not_stated is not allowed here"
    assert sh.mark_problem(f["topics"], ["a", "b"]) is None and sh.mark_problem(f["topics"], "not_stated") is None
    assert sh.mark_problem(f["topics"], ["a", "a"]) == "repeated option"
    assert sh.mark_problem(f["topics"], ["z"]) == "unknown option"
    assert sh.mark_problem(f["note"], "x" * 21) == "text too long"


def export_for(sheet: dict, digest: str, marks: dict) -> dict:
    return {"sheet_id": sheet["sheet_id"], "sheet_hash": digest, "rater": "M", "exported_at": "2026-12-01T10:00:00Z",
            "items": {k: {"marks": m, "first_at": "t", "last_at": "t"} for k, m in marks.items()}}


def test_export_problems_and_counts():
    sheet, _ = sh.build(spec())
    digest = sh.sheet_hash(sheet)
    good = export_for(sheet, digest, {"i1": {"brand": 2, "creator": 3}, "i2": {"brand": 1}})
    assert sh.export_problems(good, sheet, digest) == []
    assert sh.counts(good, sheet) == {"items": 5, "done": 1, "partial": 1, "untouched": 3, "marks": 3}
    assert sh.export_problems(good | {"sheet_hash": "0" * 64}, sheet, digest) == ["the export's sheet hash differs from this sheet"]
    bad = export_for(sheet, digest, {"i9": {"brand": 1}, "i1": {"brand": 7, "colour": 1}})
    out = sh.export_problems(bad, sheet, digest)
    assert "i9: not an item of this sheet" in out and "i1.brand: rating not in the scale" in out
    assert "i1.colour: unknown field" in out


def test_page_is_self_contained_and_embeds_the_sheet_safely():
    sheet, _ = sh.build(spec())
    digest = sh.sheet_hash(sheet)
    html = pg.render(sheet, digest)
    assert not re.search(r"<script[^>]+src=|<link|https?://|@import|url\(", html)
    assert "<title>Demo &lt;ratings&gt;</title>" in html
    data = re.search(r'<script type="application/json" id="sheet-data">(.*?)</script>', html, re.S).group(1)
    assert "</script>" not in data and "<!--" not in data
    assert json.loads(data) == sheet
    assert f'const SHEET_HASH = "{digest}";' in html


def test_build_folder_refuses_rebuilds_and_import_verifies_everything(tmp_path):
    folder = fs.build_folder(tmp_path, spec())
    assert {p.name for p in folder.iterdir()} == {"demo_v1.html", "sheet.json", "key_map.json", "manifest.json"}
    with pytest.raises(sh.SheetError, match="already exists"):
        fs.build_folder(tmp_path, spec())
    sheet, digest = fs.load_sheet(folder)
    export = tmp_path / "demo_v1_20261201-1000.json"
    export.write_text(json.dumps(export_for(sheet, digest, {"i1": {"brand": 2, "creator": 3, "topics": "not_stated"}})))
    report = fs.import_export(folder, export)
    assert report["done"] == 1 and report["export_sha256"] == fs.file_sha(export)
    joined = json.loads(next((folder / "imports").glob("*_marks_by_ref.json")).read_text())
    assert list(joined) == [json.loads((folder / "key_map.json").read_text())["i1"]]
    export.write_text(json.dumps(export_for(sheet, "f" * 64, {})))
    with pytest.raises(sh.SheetError, match="sheet hash differs"):
        fs.import_export(folder, export)
    page = folder / "demo_v1.html"
    page.write_text(page.read_text() + " ")
    with pytest.raises(sh.SheetError, match="page was edited"):
        fs.load_sheet(folder)


PAGE_CHECK = r"""
const fs = require("fs");
const { JSDOM } = require("jsdom");
const html = fs.readFileSync(process.argv[2], "utf8");
const out = {};
function open(store) {
  return new JSDOM(html, { runScripts: "dangerously", url: "http://localhost/sheet.html",
    beforeParse(w) {
      if (store) for (const [k, v] of Object.entries(store)) w.localStorage.setItem(k, v);
      w.confirm = () => true; w.alert = (m) => { out.alert = m; }; w.scrollTo = () => {};
      w.URL.createObjectURL = (blob) => { out.blob = blob; return "blob:x"; }; w.URL.revokeObjectURL = () => {};
    } });
}
const key = (w, k) => w.document.dispatchEvent(new w.KeyboardEvent("keydown", { key: k, bubbles: true }));
(async () => {
  let dom = open(), w = dom.window;
  key(w, "2"); key(w, "3");
  out.afterRate = w.document.getElementById("count").textContent;
  key(w, "n");
  out.savedText = w.document.getElementById("saved").textContent.startsWith("saved");
  const store = {}; for (let i = 0; i < w.localStorage.length; i++) { const k = w.localStorage.key(i); store[k] = w.localStorage.getItem(k); }
  out.storeKeys = Object.keys(store);
  dom = open(store); w = dom.window;
  out.restored = w.document.getElementById("count").textContent;
  out.restoredIndex = JSON.parse(Object.values(store)[0]).index;
  const boxes = [...w.document.querySelectorAll("#form input[type=checkbox]")];
  boxes[1].checked = true; boxes[1].dispatchEvent(new w.Event("change"));
  const nsBox = [...w.document.querySelectorAll("#form input[type=checkbox]")].pop();
  const afterMulti = JSON.parse(w.localStorage.getItem(Object.keys(store)[0])).items.i2.marks.topics;
  nsBox.checked = true; nsBox.dispatchEvent(new w.Event("change"));
  const afterNs = JSON.parse(w.localStorage.getItem(Object.keys(store)[0])).items.i2.marks.topics;
  out.multi = [afterMulti, afterNs];
  let clicked = null;
  w.HTMLAnchorElement.prototype.click = function () { clicked = this.getAttribute("download"); };
  w.document.getElementById("export").click();
  out.exportName = clicked;
  const text = await new Promise((r) => { const fr = new w.FileReader(); fr.onload = () => r(fr.result); fr.readAsText(out.blob); });
  const exported = JSON.parse(text);
  out.exported = { sheet_id: exported.sheet_id, hash: exported.sheet_hash.length, items: Object.keys(exported.items).sort() };
  const fresh = open(); const fw = fresh.window;
  const file = new fw.File([JSON.stringify(exported)], "backup.json", { type: "application/json" });
  fw.importJson(file);
  await new Promise((r) => setTimeout(r, 50));
  out.imported = fw.document.getElementById("count").textContent;
  const wrong = new fw.File([JSON.stringify(Object.assign({}, exported, { sheet_hash: "x" }))], "w.json");
  fw.importJson(wrong);
  await new Promise((r) => setTimeout(r, 50));
  out.wrongAlert = out.alert || "";
  console.log(JSON.stringify(out));
})();
"""


def test_page_behaviour_in_jsdom(tmp_path):
    """Keys 0-3 and N, autosave, restore after reopening, export name and content, import and a refused import."""
    node = shutil.which("node")
    modules = REPO / "frontend" / "node_modules"
    if node is None or not (modules / "jsdom").exists():
        pytest.skip("node or jsdom not available")
    folder = fs.build_folder(tmp_path, spec())
    script = tmp_path / "check.js"
    script.write_text(PAGE_CHECK)
    out = subprocess.run([node, str(script), str(folder / "demo_v1.html")], capture_output=True, text=True,
                         timeout=120, env={**os.environ, "NODE_PATH": str(modules)})
    assert out.returncode == 0, out.stderr[-2000:]
    result = json.loads(out.stdout.strip().splitlines()[-1])
    digest = json.loads((folder / "manifest.json").read_text())["sheet_hash"]
    assert result["afterRate"] == "1 / 5 done"
    assert result["savedText"] is True and result["storeKeys"] == [f"humansheet:demo_v1:{digest}"]
    assert result["restored"] == "1 / 5 done" and result["restoredIndex"] == 1
    assert re.fullmatch(r"demo_v1_\d{8}-\d{4}\.json", result["exportName"])
    assert result["exported"] == {"sheet_id": "demo_v1", "hash": 64, "items": ["i1", "i2"]}
    assert result["imported"] == "1 / 5 done"
    assert "another sheet" in result["wrongAlert"]
    assert result["multi"] == [["b"], "not_stated"]


def ranked_spec() -> dict:
    return {
        "sheet_id": "ranked_v1", "title": "Ranked", "seed": "s", "how_to": ["Pick."],
        "panels": [{"title": "Guide", "lines": ["Rule one."]}],
        "fields": [{"name": "fmt", "kind": "ranked", "max": 2,
                    "options": [{"value": v, "label": v.upper(), "group": g, "hint": f"about {v}"}
                                for v, g in (("a", "G1"), ("b", "G2"), ("c", "G2"))]}],
        "items": [{"ref": "r1", "blocks": [{"label": "Brief", "text": "x"}], "group_first": {"fmt": ["G2"]}}],
    }


def test_ranked_fields_keep_order_and_respect_max():
    sheet, _ = sh.build(ranked_spec())
    field = sheet["fields"][0]
    assert field["max"] == 2 and field["options"][0]["hint"] == "about a"
    assert sheet["panels"] == [{"title": "Guide", "lines": ["Rule one."]}]
    assert sheet["items"][0]["group_first"] == {"fmt": ["G2"]}
    assert sh.mark_problem(field, ["c", "a"]) is None
    assert sh.mark_problem(field, ["a", "b", "c"]) == "more than 2 options"


RANKED_CHECK = r"""
const fs = require("fs");
const { JSDOM } = require("jsdom");
const dom = new JSDOM(fs.readFileSync(process.argv[2], "utf8"), { runScripts: "dangerously", url: "http://localhost/s.html",
  beforeParse(w) { w.scrollTo = () => {}; } });
const w = dom.window, d = w.document;
const rows = () => [...d.querySelectorAll("#form label.opt")];
const out = { order: rows().map((r) => r.textContent), hint: rows()[0].title, panel: d.querySelector("details.panel summary").textContent };
const pick = (label) => { const r = rows().find((x) => x.textContent === label); const i = r.querySelector("input"); i.checked = true; i.dispatchEvent(new w.Event("change")); };
pick("C"); pick("A");
out.chips = [...d.querySelectorAll("#form .chip")].map((c) => c.textContent);
out.disabled = rows().filter((r) => r.querySelector("input").disabled).map((r) => r.textContent);
console.log(JSON.stringify(out));
"""


def test_ranked_page_in_jsdom(tmp_path):
    node = shutil.which("node")
    modules = REPO / "frontend" / "node_modules"
    if node is None or not (modules / "jsdom").exists():
        pytest.skip("node or jsdom not available")
    folder = fs.build_folder(tmp_path, ranked_spec())
    script = tmp_path / "ranked.js"
    script.write_text(RANKED_CHECK)
    out = subprocess.run([node, str(script), str(folder / "ranked_v1.html")], capture_output=True, text=True,
                         timeout=120, env={**os.environ, "NODE_PATH": str(modules)})
    assert out.returncode == 0, out.stderr[-2000:]
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["order"] == ["B", "C", "A"]  # the item's group G2 first
    assert result["hint"] == "about b" and result["panel"] == "Guide"
    assert result["chips"] == ["1. C", "2. A"]  # chosen order kept
    assert result["disabled"] == ["B"]  # max 2 reached

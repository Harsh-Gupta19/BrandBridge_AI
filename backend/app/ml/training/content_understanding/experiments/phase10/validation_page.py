"""A static page of stored results for 50 VALIDATION captions (local only; never committed).

    python -m app.ml.training.content_understanding.experiments.phase10.validation_page

No server, no new models: everything comes from existing files — dataset_v1 (validation rows
only; the test file is never opened), preprocess_v2 features (+ the private removed-lines file),
the Phase 9 refit validation predictions of the selected systems (record v1), the rule files and
the record's temperatures, tau and D141 decision rules. Captions are real, so the HTML goes to
data/content_understanding/monastery_private/ (git-ignored); handles and emails are masked.

The 50 posts are chosen to include errors (about 29% of the cells are wrong): the page is for
looking at how the pipeline behaves, NOT an accuracy estimate; see the final report for scores.
"""

import html
import json
import re
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import decision_rules as DR
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, spec
from app.ml.training.content_understanding.experiments.phase3 import DATASET, ROOT
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase5 import rules as R
from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

LOCAL = ROOT / "data/content_understanding"
FEATURES = LOCAL / "features/preprocess_v2"
RUNS = LOCAL / "runs_p9_copy"
OUT = LOCAL / "monastery_private/validation_examples.html"
SEED = 20261128
N_POSTS = 50
TARGET_WRONG = 0.30
HANDLE = re.compile(r"(?<![\w.])@[A-Za-z0-9_.]{2,}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
SINGLE = [d for d in DIMENSIONS if not spec(d).multi]


def mask(text: str | None) -> str:
    """Handles and emails become @user (links stay: the page is local only)."""
    if not text:
        return ""
    return HANDLE.sub("@user", EMAIL.sub("@user", text))


def _list(v: Any) -> list:
    return [] if v is None else list(v)


# ---------- predictions (stored, Phase 9 refit; record v1) ----------


def _scores(run: str, file: str, frame: pd.DataFrame, dim: str) -> np.ndarray:
    return TR._aligned(pd.read_parquet(RUNS / run / file), frame, dim)


def dimension_results(dim: str, frame: pd.DataFrame, rec: dict) -> dict[str, dict]:
    """Per post (labelled for `dim`): prediction, confidence, top-3, abstain, decided_by, gold, right."""
    s = spec(dim)
    sel = rec["selection"][TR.SELECTION]["final"][dim]["system"]
    c = next(x for x in rec["systems"][dim] if x["name"] == sel)
    f = frame[s.mask(frame)].reset_index(drop=True)
    file = (
        "predictions_val.parquet" if "_C_" not in c["run_id"] else f"predictions_val_{dim}.parquet"
    )
    sc = _scores(c["run_id"], file, f, dim)
    decided = np.array(["MODEL"] * len(f), dtype=object)
    if dim in ("commercial_intent", "language"):
        which = "commercial" if dim == "commercial_intent" else "language"
        rs, names = TR._rule_names(f, which, rec["rules"][which]["kept"])
        sc, decided = R.override(sc, names, rs, list(s.labels))
    labels = list(s.labels)
    gold = s.gold(f)
    family = "C1" if sel == "C1" else "A"
    out: dict[str, dict] = {}
    if s.multi:
        r = c["decision_rule"]
        thr = DR.apply_rule(r["rule"], TR._rule_fitted(r["fitted_on_all_validation"]), sc)
        pred = sc >= np.asarray(thr)
        for i, pid in enumerate(f.post_id):
            p = {labels[j] for j in np.flatnonzero(pred[i])}
            g = {labels[j] for j in np.flatnonzero(gold[i])}
            top = np.argsort(-sc[i])[:3]
            out[pid] = {"kind": "multi", "family": family, "decided_by": "MODEL",
                        "predicted": sorted(p), "gold": sorted(g), "right": p == g,
                        "top3": [[labels[j], float(sc[i, j])] for j in top], "rule": r["rule"]}  # fmt: skip
        return out
    cal = c["calibration"]
    probs = CAL.apply_temperature(sc, cal["temperature"]["final"])
    tau = cal["tau"]["final"]
    for i, pid in enumerate(f.post_id):
        top = np.argsort(-probs[i])[:3]
        k = int(top[0])
        out[pid] = {"kind": "single", "family": family, "decided_by": str(decided[i]),
                    "predicted": labels[k], "confidence": float(probs[i, k]),
                    "abstain": bool(probs[i, k] < tau), "tau": tau,
                    "top3": [[labels[j], float(probs[i, j])] for j in top],
                    "gold": labels[int(gold[i])], "right": k == int(gold[i])}  # fmt: skip
    return out


# ---------- selection ----------


def pick(posts: pd.DataFrame, results: dict[str, dict], seed: int = SEED) -> list[str]:
    """50 posts: quotas first (platform, categories, sponsored, hinglish / hindi, one wrong per
    dimension), then fill toward ~30% wrong cells; public posts before synthetic ones."""
    rng = np.random.default_rng(seed)
    order = posts.assign(_r=rng.random(len(posts)))
    order["_pub"] = order.data_provenance != "SYNTHETIC"
    order = order.sort_values(["_pub", "_r"], ascending=[False, True])
    cells = {
        pid: {d: results[d][pid]["right"] for d in DIMENSIONS if pid in results[d]}
        for pid in order.post_id
    }
    chosen: list[str] = []
    per_platform = {"INSTAGRAM": 0, "YOUTUBE": 0}
    info = order.set_index("post_id")

    def ok(pid: str) -> bool:
        return pid not in chosen and per_platform[info.at[pid, "platform"]] < N_POSTS // 2

    def add(pid: str) -> None:
        chosen.append(pid)
        per_platform[info.at[pid, "platform"]] += 1

    def first(cond) -> None:
        for pid in order.post_id:
            if ok(pid) and cond(pid):
                add(pid)
                return

    for dim in DIMENSIONS:  # at least one wrong prediction per dimension
        first(lambda p, d=dim: cells[p].get(d) is False)
    for lab in (
        "brand_sponsored",
        "affiliate_marketplace",
        "brand_sponsored",
        "affiliate_marketplace",
    ):
        first(lambda p, lab=lab: info.at[p, "commercial_intent"] == lab)
    for lab in ("hinglish", "hinglish", "hinglish", "hindi", "hindi"):
        first(lambda p, lab=lab: info.at[p, "language"] == lab)
    while len({info.at[p, "category"] for p in chosen}) < 10:
        have = {info.at[p, "category"] for p in chosen}
        before = len(chosen)
        first(lambda p, have=have: info.at[p, "category"] not in have)
        if len(chosen) == before:
            break

    def wrong_rate(ids: list[str]) -> float:
        v = [not x for p in ids for x in cells[p].values()]
        return float(np.mean(v)) if v else 0.0

    for pid in order.post_id:
        if len(chosen) >= N_POSTS:
            break
        if not ok(pid):
            continue
        has_wrong = any(x is False for x in cells[pid].values())
        if (wrong_rate(chosen) < TARGET_WRONG) == has_wrong:
            add(pid)
    for pid in order.post_id:  # top up if the steering left gaps
        if len(chosen) >= N_POSTS:
            break
        if ok(pid):
            add(pid)
    return chosen


# ---------- page ----------


def post_record(pid: str, row: pd.Series, removed: list, results: dict[str, dict]) -> dict:
    feat = row
    return {
        "id": pid[:8],
        "platform": row.platform.lower(),
        "provenance": "synthetic" if row.data_provenance == "SYNTHETIC" else "public",
        "caption": mask(row.caption),
        "body": mask(feat.body_clean),
        "removed": [{"rule": r["rule"], "text": mask(r["text"])} for r in removed],
        "links": [
            {"type": x["type"], "domain": x["domain"], "affiliate": bool(x.get("affiliate"))}
            for x in _list(feat.links)
        ],  # fmt: skip
        "tags": {
            "content": _list(feat.hashtags_content),
            "generic": _list(feat.hashtags_generic),
            "disclosure": _list(feat.hashtags_disclosure),
        },  # fmt: skip
        "model_input": mask(feat.model_input_256),
        "truncated": bool(feat.truncated_256),
        "tokens": int(feat.tokens_256),
        "body_tokens": int(feat.body_tokens),
        "language_input": mask(feat.language_input),
        "results": {d: results[d].get(pid) for d in DIMENSIONS},
    }


def build() -> tuple[list[dict], dict]:
    from app.ml.training.content_understanding.dataset_io import load_dataset

    rec = TR.locked_record()
    ds = load_dataset(DATASET, ("validation",))  # validation only; the test file is never read
    feats = pd.read_parquet(FEATURES / "features_trainval.parquet")
    priv = pd.read_parquet(
        FEATURES / "features_private.parquet", columns=["post_id", "removed_lines"]
    )
    frame = ds.merge(feats[["post_id"] + [c for c in feats.columns if c not in ds.columns]], on="post_id",
                     how="left", validate="one_to_one").sort_values("post_id").reset_index(drop=True)  # fmt: skip
    results = {dim: dimension_results(dim, frame, rec) for dim in DIMENSIONS}
    base = frame[
        frame.post_id.isin(results["category"]) & frame.post_id.isin(results["commercial_intent"])
    ]
    ids = pick(base, results)
    fi = frame.set_index("post_id")
    removed = priv.set_index("post_id").removed_lines
    posts = [post_record(p, fi.loc[p], _list(removed.get(p)), results) for p in ids]
    cells = [r["right"] for p in posts for r in p["results"].values() if r]
    mix = {
        "posts": len(posts),
        "platform": pd.Series([p["platform"] for p in posts]).value_counts().to_dict(),
        "provenance": pd.Series([p["provenance"] for p in posts]).value_counts().to_dict(),
        "categories": int(fi.loc[ids].category.nunique()),
        "commercial": fi.loc[ids].commercial_intent.value_counts().to_dict(),
        "language": fi.loc[ids].language.value_counts().to_dict(),
        "wrong_cells": int(sum(not x for x in cells)),
        "cells": len(cells),
        "wrong_by_dimension": {
            d: int(sum(1 for p in posts if p["results"][d] and not p["results"][d]["right"]))
            for d in DIMENSIONS
        },  # fmt: skip
        "posts_with_a_wrong_cell": int(
            sum(any(r and not r["right"] for r in p["results"].values()) for p in posts)
        ),
    }
    return posts, mix


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Validation examples — local</title>
<style>
:root{--bg:#f7f7f8;--card:#fff;--fg:#17181c;--muted:#61646e;--border:#e2e3e7;--accent:#e2573f;
--ok:#1f8a4c;--bad:#c4372c;--chip:#eef0f3;--content:#e6f0ff;--generic:#f1f1f1;--disclosure:#ffeccf;--mono:#f2f3f5}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#0e111a;--card:#161b26;--fg:#e9eaee;
--muted:#9aa0ad;--border:#283041;--accent:#f06a52;--ok:#46c37b;--bad:#ef6a5e;--chip:#222a38;--content:#1d2d4a;
--generic:#262b35;--disclosure:#4a3618;--mono:#1b2130}}
:root[data-theme=dark]{--bg:#0e111a;--card:#161b26;--fg:#e9eaee;--muted:#9aa0ad;--border:#283041;--accent:#f06a52;
--ok:#46c37b;--bad:#ef6a5e;--chip:#222a38;--content:#1d2d4a;--generic:#262b35;--disclosure:#4a3618;--mono:#1b2130}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
header{display:flex;justify-content:space-between;align-items:center;padding:14px 20px;border-bottom:1px solid var(--border)}
h1{font-size:18px;margin:0}.muted{color:var(--muted)}.layout{display:grid;grid-template-columns:320px 1fr;gap:16px;padding:16px 20px}
@media (max-width:860px){.layout{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px 16px;margin-bottom:14px}
.card h2{font-size:14px;margin:0 0 10px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.filters{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}select,button,label.toggle{font:inherit;color:var(--fg);
background:var(--card);border:1px solid var(--border);border-radius:8px;padding:4px 8px}
.list{max-height:calc(100vh - 170px);overflow:auto;display:flex;flex-direction:column;gap:6px}
.item{text-align:left;cursor:pointer;border:1px solid var(--border);background:var(--card);border-radius:10px;padding:8px 10px}
.item.active{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}.item .snip{display:block;color:var(--muted);
white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.badge{display:inline-block;font-size:11px;padding:1px 7px;
border-radius:999px;background:var(--chip);margin-right:4px}.badge.bad{background:var(--bad);color:#fff}
.badge.rule{background:var(--accent);color:#fff}.badge.fam{background:var(--fg);color:var(--bg)}
pre{white-space:pre-wrap;word-break:break-word;margin:0;font:inherit}.mono{font-family:ui-monospace,Menlo,monospace;
font-size:12.5px;background:var(--mono);border-radius:8px;padding:10px}.cut{color:var(--bad);font-weight:700}
.removed{text-decoration:line-through;color:var(--muted)}.chip{display:inline-block;border-radius:6px;padding:1px 6px;margin:2px;
font-size:12px}.chip.content{background:var(--content)}.chip.generic{background:var(--generic)}
.chip.disclosure{background:var(--disclosure)}table{width:100%;border-collapse:collapse}td,th{text-align:left;
padding:7px 6px;border-bottom:1px solid var(--border);vertical-align:top}th{color:var(--muted);font-weight:600}
.bar{height:8px;background:var(--chip);border-radius:99px;width:120px;display:inline-block;vertical-align:middle;margin-right:6px}
.bar>span{display:block;height:100%;border-radius:99px;background:var(--accent)}.ok{color:var(--ok);font-weight:700}
.bad{color:var(--bad);font-weight:700}.banner{margin:12px 20px 0;padding:10px 14px;border-radius:10px;
border:1px solid var(--accent);background:var(--card);font-weight:600}.top3{color:var(--muted);font-size:12px}.sub{margin:10px 0 4px;font-weight:600}
</style></head><body>
<header><div><h1>Validation examples (local only)</h1><div class="muted">__SUMMARY__</div></div>
<button id="theme" type="button">Theme</button></header>
<div class="banner">__BANNER__</div>
<div class="layout"><aside><div class="filters">
<select id="fPlatform"><option value="">All platforms</option><option>instagram</option><option>youtube</option></select>
<select id="fDim"><option value="">Any dimension</option>__DIM_OPTIONS__</select>
<label class="toggle"><input type="checkbox" id="fWrong"> wrong only</label></div>
<div class="muted" id="count"></div><div class="list" id="list"></div></aside>
<main id="detail"></main></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const POSTS=JSON.parse(document.getElementById("data").textContent);
const DIMS=__DIMS__;let current=0;
const el=(t,c,txt)=>{const e=document.createElement(t);if(c)e.className=c;if(txt!==undefined)e.textContent=txt;return e;};
const words=s=>String(s).replace(/__/g," › ").replace(/_/g," ");
const wrongIn=(p,d)=>{const r=p.results[d];return !!(r&&!r.right);};
function visible(){const pl=fPlatform.value,d=fDim.value,w=fWrong.checked;
 return POSTS.map((p,i)=>[p,i]).filter(([p])=>(!pl||p.platform===pl)&&(!w||(d?wrongIn(p,d):DIMS.some(x=>wrongIn(p,x))))&&(!d||p.results[d]));}
function renderList(){const L=document.getElementById("list");L.replaceChildren();const v=visible();
 document.getElementById("count").textContent=v.length+" of "+POSTS.length+" posts";
 v.forEach(([p,i])=>{const b=el("button","item"+(i===current?" active":""));b.type="button";
  const head=el("div");head.append(el("span","badge",p.platform),el("span","badge",p.provenance));
  const nw=DIMS.filter(d=>wrongIn(p,d)).length;if(nw)head.append(el("span","badge bad",nw+" wrong"));
  b.append(head,el("span","snip",p.caption||"(empty)"));b.onclick=()=>{current=i;renderList();renderDetail();};L.append(b);});}
function card(title){const c=el("section","card");c.append(el("h2","",title));return c;}
function renderDetail(){const p=POSTS[current],D=document.getElementById("detail");D.replaceChildren();
 const c1=card("1 · Caption");c1.append(el("pre","",p.caption||"(empty)"));D.append(c1);
 const c2=card("2 · Preprocessed caption");c2.append(el("div","sub","Cleaned body"),el("pre","",p.body||"(empty)"));
 if(p.removed.length){c2.append(el("div","sub","Removed lines"));p.removed.forEach(r=>{const d=el("div");
  d.append(el("span","removed",r.text),document.createTextNode(" "),el("span","badge",words(r.rule)));c2.append(d);});}
 c2.append(el("div","sub","Hashtags"));const tg=el("div");["content","generic","disclosure"].forEach(k=>p.tags[k].forEach(t=>{
  const s=el("span","chip "+k,"#"+t);s.title=k;tg.append(s);}));if(!tg.childNodes.length)tg.append(el("span","muted","none"));c2.append(tg);
 c2.append(el("div","sub","Links"));const lk=el("div");p.links.forEach(l=>lk.append(el("span","chip generic",words(l.type)+(l.affiliate?" · affiliate":"")+" · "+l.domain)));
 if(!p.links.length)lk.append(el("span","muted","none"));c2.append(lk);
 c2.append(el("div","sub","Model input (256 tokens: "+p.tokens+" used, body "+p.body_tokens+" tokens)"));
 const mi=el("pre","mono",p.model_input);if(p.truncated){mi.append(el("span","cut"," ✂ cut at 256 tokens"));}c2.append(mi);
 c2.append(el("div","sub","Language input"),el("pre","mono",p.language_input||"(empty)"));D.append(c2);
 const c3=card("3 · Results (selected systems, stored validation predictions)");const t=el("table");
 const h=el("tr");["Dimension","Prediction","Confidence","Gold",""].forEach(x=>h.append(el("th","",x)));t.append(h);
 DIMS.forEach(d=>{const r=p.results[d],tr=el("tr");tr.append(el("td","",words(d)));
  if(!r){tr.append(el("td","muted","not labelled / not scored"),el("td"),el("td"),el("td"));t.append(tr);return;}
  const pc=el("td");pc.append(el("span","badge fam",r.family));if(r.decided_by==="RULE")pc.append(el("span","badge rule","RULE"));
  if(r.kind==="single"){pc.append(document.createTextNode(words(r.predicted)));if(r.abstain)pc.append(el("span","badge"," abstain "));
   pc.append(el("div","top3","top-3: "+r.top3.map(x=>words(x[0])+" "+x[1].toFixed(2)).join(" · ")));}
  else{pc.append(document.createTextNode(r.predicted.length?r.predicted.map(words).join(", "):"(none)"));
   pc.append(el("div","top3","top scores: "+r.top3.map(x=>words(x[0])+" "+x[1].toFixed(2)).join(" · ")));}
  const cc=el("td");if(r.kind==="single"){const bar=el("span","bar"),f=el("span");f.style.width=(100*r.confidence).toFixed(0)+"%";
   bar.append(f);cc.append(bar,document.createTextNode(r.confidence.toFixed(2)+" (τ "+r.tau.toFixed(2)+")"));}else cc.append(el("span","muted","rule: "+r.rule));
  const g=el("td","",r.kind==="single"?words(r.gold):(r.gold.length?r.gold.map(words).join(", "):"(none)"));
  tr.append(pc,cc,g,el("td",r.right?"ok":"bad",r.right?"✓":"✗"));t.append(tr);});c3.append(t);D.append(c3);}
const fPlatform=document.getElementById("fPlatform"),fDim=document.getElementById("fDim"),fWrong=document.getElementById("fWrong");
[fPlatform,fDim,fWrong].forEach(x=>x.onchange=()=>{const v=visible();if(v.length&&!v.some(([,i])=>i===current))current=v[0][1];renderList();renderDetail();});
document.getElementById("theme").onclick=()=>{const r=document.documentElement,cur=r.dataset.theme||
 (matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");r.dataset.theme=cur==="dark"?"light":"dark";};
renderList();renderDetail();
</script></body></html>
"""


def banner(mix: dict) -> str:
    rate = mix["wrong_cells"] / max(mix["cells"], 1)
    return (
        f"{mix['posts']} validation posts chosen to include errors (~{rate:.0%} of cells wrong). "
        "Not an accuracy estimate; see the report for scores."
    )


def page(posts: list[dict], mix: dict) -> str:
    data = json.dumps(posts, ensure_ascii=False).replace("</", "<\\/")
    summary = (
        f"{mix['posts']} validation posts · {mix['platform'].get('instagram', 0)} Instagram, "
        f"{mix['platform'].get('youtube', 0)} YouTube · {mix['wrong_cells']} of {mix['cells']} predictions "
        "wrong · real captions: keep this file local"
    )
    options = "".join(
        f'<option value="{d}">{html.escape(d.replace("_", " "))}</option>' for d in DIMENSIONS
    )
    return (
        PAGE.replace("__DATA__", data)
        .replace("__DIMS__", json.dumps(list(DIMENSIONS)))
        .replace("__DIM_OPTIONS__", options)
        .replace("__SUMMARY__", html.escape(summary))
        .replace("__BANNER__", html.escape(banner(mix)))
    )


def main() -> None:
    posts, mix = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page(posts, mix), encoding="utf-8")
    print(json.dumps({"written": str(OUT), **mix}, indent=1, default=int))


if __name__ == "__main__":
    main()

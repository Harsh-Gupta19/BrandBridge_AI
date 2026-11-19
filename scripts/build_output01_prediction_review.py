"""Private local-only caption/prediction review; no inference or database access."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.output_01.portable.brandbridge_output01.inference_schema import (
    Output01Row,
)
from experiments.output_01.portable.brandbridge_output01.preprocessing import (
    prepare,
    sha,
)
from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.val_io import (
    csv_file,
    seal,
    verified,
)


def joined_records(predictions, original, metadata, asset, notes):
    if len({r["post_id"] for r in predictions}) != len(predictions):
        raise ValueError("duplicate prediction IDs")
    if {r["post_id"] for r in predictions} != set(original) or set(original) != set(
        metadata
    ):
        raise ValueError("caption/prediction ID sets differ")
    rows = []
    for i, p in enumerate(predictions):
        source = original[p["post_id"]]
        meta = metadata[p["post_id"]]
        if p["creator_id"] != source["creator_id"]:
            raise ValueError("creator join mismatch")
        prepared = prepare(source["caption"], source.get("stored_hashtags"), asset)
        if (
            sha(prepared["model_text"]) != p["input_hash"]
            or prepared["model_text"] != p["model_text"]
        ):
            raise ValueError("caption/model-input hash mismatch")
        if p["input_index"] != i:
            raise ValueError("prediction row order changed")
        state, heads, note = notes[i]
        if state not in ("plausible", "inspect", "context"):
            raise ValueError("unknown qualitative review status")
        rows.append(
            {
                "number": i + 1,
                "caption": source["caption"],
                "stored_hashtags": source.get("stored_hashtags"),
                "platform": meta["platform"],
                "provenance": meta["data_provenance"],
                "prediction": p,
                "review": {
                    "status": state,
                    "fields": heads,
                    "note": note,
                    "source": "AI caption-only qualitative review; not adjudicated truth",
                },
            }
        )
    return rows


def safe_json(value):
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_page(rows, summary):
    payload = safe_json({"rows": rows, "summary": summary})
    return TEMPLATE.replace("__PAYLOAD__", payload)


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BrandBridge · 50-caption prediction review</title>
<style>
:root{--navy:#12243e;--teal:#006e68;--ink:#18283d;--muted:#526279;--line:#dce3ed;--bg:#f3f6fb;--orange:#9a4b08;--purple:#6d3f96}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}button,input,select{font:inherit}button,select{cursor:pointer}button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #389dce;outline-offset:2px}header{background:var(--navy);color:white;padding:20px max(24px,calc((100% - 1400px)/2));display:flex;justify-content:space-between;align-items:center;gap:20px}.brand{font-size:20px;font-weight:750}.subbrand{font-size:14px;color:#bbd0e3}.private{font-size:14px;border:1px solid #69819b;border-radius:40px;padding:5px 12px}main{max-width:1448px;margin:auto;padding:28px 24px 60px}h1{font-size:clamp(28px,4vw,42px);letter-spacing:-1.3px;margin:0 0 8px;line-height:1.2}h2{font-size:21px;margin:0 0 14px}h3{font-size:16px;margin:0 0 8px}.lead{color:var(--muted);max-width:1000px}.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:24px 0}.stat{background:white;border:1px solid var(--line);border-radius:12px;padding:18px}.stat strong{display:block;font-size:30px;line-height:1.2}.stat span{font-size:14px;color:var(--muted)}.notice{padding:16px 18px;background:#e7f1f5;border-left:4px solid var(--teal);border-radius:6px;margin:18px 0}.notice p{margin:0 0 6px}.notice p:last-child{margin:0}.overview{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin:22px 0}.panel{border:1px solid var(--line);background:white;border-radius:12px;padding:20px}.barrow{display:grid;grid-template-columns:minmax(135px,1fr) 2fr 28px;gap:9px;align-items:center;font-size:14px;margin:7px 0}.track{background:#edf1f7;border-radius:6px;height:12px;overflow:hidden}.fill{height:100%;background:var(--teal)}.small{font-size:14px;color:var(--muted)}.review-counts{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0}.review-counts button{border:1px solid var(--line);background:#fff;border-radius:8px;padding:9px 12px;color:var(--ink)}.toolbar{position:sticky;top:0;z-index:3;background:#f3f6fbf5;backdrop-filter:blur(8px);border:1px solid var(--line);border-radius:12px;padding:14px;margin:22px 0 16px;display:grid;grid-template-columns:1.5fr repeat(4,1fr);gap:10px}.toolbar label{font-size:14px;color:var(--muted);display:flex;flex-direction:column;gap:5px}input,select{width:100%;padding:10px;border:1px solid #b8c5d6;border-radius:6px;background:#fff;color:var(--ink);min-width:0}select{appearance:none;background-image:linear-gradient(45deg,transparent 50%,#526279 50%),linear-gradient(135deg,#526279 50%,transparent 50%);background-position:calc(100% - 16px) 50%,calc(100% - 11px) 50%;background-size:5px 5px;background-repeat:no-repeat;padding-right:26px}.showing{display:flex;justify-content:space-between;align-items:center;gap:15px;margin:14px 0}.plain{background:white;border:1px solid var(--line);border-radius:6px;padding:6px 12px;color:var(--ink)}.post{background:white;border:1px solid var(--line);border-radius:12px;margin:16px 0;overflow:hidden}.posttop{padding:16px 20px;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}.posttop strong{font-size:18px}.badges{display:flex;align-items:center;gap:7px;flex-wrap:wrap}.badge{display:inline-block;border-radius:5px;font-size:14px;padding:3px 8px;background:#edf2f8;color:#34475e}.instagram{background:#f1eafa;color:#663991}.youtube{background:#fff0ef;color:#a02b27}.inspect{background:#fff0de;color:#8e4807}.context{background:#eaf0fa;color:#355b8b}.plausible{background:#e5f3ee;color:#206650}.twocol{display:grid;grid-template-columns:1fr 1fr}.captionbox,.predictionbox{padding:20px;min-width:0}.captionbox{border-right:1px solid var(--line);background:#fbfcff}.caption{white-space:pre-wrap;overflow-wrap:anywhere;max-height:260px;overflow:auto;line-height:1.7}.field{margin:14px 0}.label{font-size:14px;color:var(--muted);margin-bottom:4px}.category{font-size:21px;font-weight:720;line-height:1.3}.confidence{color:var(--teal);font-size:15px;font-weight:650;margin:8px 0}.chips{display:flex;gap:6px;flex-wrap:wrap}.chip{padding:3px 7px;background:#edf3f7;border:1px solid #dce6ed;border-radius:5px;font-size:14px;overflow-wrap:anywhere;max-width:100%}.twofields{display:grid;grid-template-columns:1fr 1fr;gap:16px}.reviewnote{border-top:1px solid var(--line);padding:16px 20px;background:#fafbfe}.reviewnote p{margin:8px 0 0}.reviewnote .small{margin-top:6px}.tokenwarn{padding:10px;background:#fff3df;border-radius:6px;font-size:14px;margin:12px 0}.lowwarn{padding:10px;background:#fff0ef;border-radius:6px;font-size:14px;margin:12px 0}details{margin-top:13px}summary{cursor:pointer;color:#315a82;font-size:14px;font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.6 ui-monospace,monospace;background:#f0f3f8;border-radius:6px;padding:12px;max-height:320px;overflow:auto}.ident{font-size:13px;color:#6a788c;overflow-wrap:anywhere;margin-top:14px}.top3row{display:flex;justify-content:space-between;gap:12px;font-size:14px;margin:5px 0}footer{margin-top:30px;color:var(--muted);font-size:14px}.empty{padding:50px;text-align:center;color:var(--muted)}@media(max-width:950px){.toolbar{grid-template-columns:1fr 1fr;position:static}.toolbar label:first-child{grid-column:1/-1}.overview{grid-template-columns:1fr}}@media(max-width:650px){main{padding:22px 12px}.stats{grid-template-columns:1fr 1fr}.twocol{grid-template-columns:1fr}.captionbox{border-right:0;border-bottom:1px solid var(--line)}header{padding:16px}.private{display:none}.twofields{grid-template-columns:1fr}.posttop,.captionbox,.predictionbox,.reviewnote{padding:16px}}@media print{.toolbar,.showing,button{display:none}.post{break-inside:avoid}.caption{max-height:none}.overview{display:none}header{background:white;color:black}}
</style></head><body><header><div><div class="brand">BrandBridge</div><div class="subbrand">Output01 · frozen MLP · exploratory review</div></div><span class="private">Private local report · no network requests</span></header><main>
<h1>50 captions, side by side.</h1><div class="lead">Read the original caption, inspect all five predictions, and compare them with a caption-only AI review. Predictions are preserved exactly; review notes do not change model outputs or database labels.</div>
<div class="stats"><div class="stat"><strong id="total"></strong><span>completed predictions · 25 per platform</span></div><div class="stat"><strong id="flagged"></strong><span>model review flags · confidence below 0.50</span></div><div class="stat"><strong id="truncated"></strong><span>captions truncated to max128 tokens</span></div><div class="stat"><strong id="creators"></strong><span>creators · familiar development creators</span></div></div>
<div class="notice"><p><b>How to interpret this sample</b></p><p>Instagram: 25 synthetic captions from 11 creators. YouTube: 25 public-observable captions from 25 creators. All posts were outside the 95,877-post dataset, but their creators have other development posts. This is an exploratory convenience sample, not an independent accuracy estimate.</p><p>No verified true labels were supplied. Confidence is an uncalibrated model score; high confidence can accompany a questionable label. Empty tags/formats mean no label exceeded the saved thresholds, not a human-confirmed absence.</p></div>
<div class="overview"><section class="panel"><h2>Predicted categories</h2><div id="chart"></div><div class="small">Counts describe this selected sample only, not database prevalence.</div></section><section class="panel"><h2>Where to look first</h2><p>Inspect specific tags, very short captions, mixed synthetic cues and generic promotional text. Some predictions look reasonable at the broad category level while their subtype, tag, format or intent is less supported.</p><div class="review-counts" id="reviewCounts"></div><p class="small">These are qualitative AI notes, not verified error counts or replacement annotations.</p><div id="emptyLabels" class="small"></div><p class="small">Model review flags and AI notes use different criteria. A letter-based gate can pass a caption that still lacks semantic context.</p></section></div>
<div class="toolbar"><label>Search captions, labels or notes<input id="search" type="search" placeholder="Try coffee, phones, Navratri…"></label><label>Platform<select id="platform"><option value="">Both platforms</option><option>INSTAGRAM</option><option>YOUTUBE</option></select></label><label>Predicted category<select id="category"><option value="">All categories</option></select></label><label>AI review note<select id="review"><option value="">All notes</option><option value="inspect">Inspect labels</option><option value="context">Context limited</option><option value="plausible">Broadly plausible</option></select></label><label>Model / input flags<select id="flag"><option value="">All captions</option><option value="low">Model review flagged</option><option value="truncated">Truncated inputs</option><option value="highinspect">High score + AI inspect note</option></select></label></div>
<div class="showing"><span id="shown" aria-live="polite"></span><div><label class="small" for="sort">Sort </label><select id="sort" style="width:auto"><option value="original">Original row order</option><option value="confidence">Lowest category score</option><option value="tokens">Longest model input</option></select> <button class="plain" id="reset">Reset</button></div></div><div id="posts"></div>
<footer><p>AI review is based on caption text and supplied hashtags only; no linked video, image, product page or song recording was inspected. Proposed concerns require human adjudication before being treated as errors. No model fitting, threshold tuning, rerun inference or database changes occurred during this review.</p><details><summary>Source identity and checks</summary><pre id="lineage"></pre></details></footer></main>
<script type="application/json" id="payload">__PAYLOAD__</script>
<script>
'use strict';
const payload=JSON.parse(document.getElementById('payload').textContent), rows=payload.rows;
const $=id=>document.getElementById(id);
const names={inspect:'Inspect labels',context:'Context limited',plausible:'Broadly plausible'};
function el(tag,cls,text){const x=document.createElement(tag);if(cls)x.className=cls;if(text!==undefined)x.textContent=text;return x;}
function prob(p){if(p===null||p===undefined)return 'Not available';if(p>=.9999&&p<1)return '≥99.99%';return (p*100).toFixed(2)+'%';}
function badge(text,cls){return el('span','badge '+(cls||''),text);}
function matches(r,f){const p=r.prediction;return (!f.platform||r.platform===f.platform)&&(!f.category||p.category===f.category)&&(!f.review||r.review.status===f.review)&&(!f.search||JSON.stringify(r).toLocaleLowerCase().includes(f.search.toLocaleLowerCase()))&&(!f.flag||(f.flag==='low'&&p.needs_review)||(f.flag==='truncated'&&p.truncated)||(f.flag==='highinspect'&&p.category_confidence>=.95&&r.review.status==='inspect'));}
function chips(values,empty,probs){const box=el('div','chips');if(!values||!values.length){box.append(el('span','small',empty));return box;}values.forEach(t=>{const chip=el('span','chip',t+(probs&&probs[t]!==undefined?' · '+prob(probs[t]):''));if(probs&&probs[t]!==undefined)chip.title='Uncalibrated label score: '+probs[t];box.append(chip);});return box;}
function field(title,value){const box=el('div','field');box.append(el('div','label',title));box.append(typeof value==='string'?el('div','',value):value);return box;}
function card(r){const p=r.prediction,article=el('article','post');article.id='post-'+r.number;
 const top=el('div','posttop'), badges=el('div','badges');top.append(el('strong','',String(r.number).padStart(2,'0')+' · '+r.platform));badges.append(badge(r.provenance==='SYNTHETIC'?'Synthetic':'Public-observable',r.platform==='INSTAGRAM'?'instagram':'youtube'),badge(names[r.review.status],r.review.status));if(p.needs_review)badges.append(badge('Model review flag','inspect'));if(p.truncated)badges.append(badge('Truncated','inspect'));top.append(badges);article.append(top);
 const columns=el('div','twocol'),left=el('section','captionbox'),right=el('section','predictionbox');left.append(el('h3','','Original caption'));const caption=el('div','caption',r.caption||'(empty)');left.append(caption);
 if((r.caption||'').length>550){const expand=el('button','plain','Expand full caption');expand.setAttribute('aria-expanded','false');expand.style.marginTop='10px';expand.onclick=()=>{const expanded=expand.getAttribute('aria-expanded')==='true';caption.style.maxHeight=expanded?'260px':'none';expand.setAttribute('aria-expanded',String(!expanded));expand.textContent=expanded?'Expand full caption':'Collapse caption';};left.append(expand);}
 if(r.stored_hashtags&&r.stored_hashtags.length)left.append(field('Stored hashtags (in addition to caption)',chips(r.stored_hashtags,'')));
 left.append(el('div','ident','Post ID: '+p.post_id),el('div','ident','Creator ID: '+p.creator_id));const detail=el('details'),sum=el('summary','','Model input before tokenisation');detail.append(sum,el('p','small','Exact pre-tokenisation string, not an assertion that every token reached the encoder. The exact token boundary is not reconstructed here.'),el('pre','',p.model_text));left.append(detail);
 right.append(el('div','label','CATEGORY'),el('div','category',p.category||'No prediction'));const confidence=el('div','confidence',prob(p.category_confidence)+' category score · uncalibrated');confidence.title=String(p.category_confidence);right.append(confidence);
 right.append(field('Subcategory',p.subcategory||'No subcategory'),el('div','small','Subcategory score: '+prob(p.subcategory_confidence)));
 right.append(field('Subject tags · returned IDs',chips(p.subject_tags,'No tags above saved thresholds',p.subject_tag_probs)),field('Editorial format',chips(p.editorial_format,'No format above saved thresholds',p.editorial_format_probs)));
 const two=el('div','twofields');two.append(field('Intent',p.intent||'Not available'),field('Intent score',prob(p.intent_confidence)));right.append(two);
 if(p.needs_review)right.append(el('div','lowwarn','Model review flag: category score below 0.50. This flag does not change the category to Unclear.'));
 right.append(el('div',p.truncated?'tokenwarn':'small',(p.truncated?'TRUNCATED · ':'Tokenisation · ')+p.token_count_before_truncation+' tokens before truncation; '+p.tokens_used+' tokens used; max'+p.max_length+'.'));
 const top3=el('details');top3.append(el('summary','','Category top 3'));(p.category_top3||[]).forEach(t=>{const line=el('div','top3row');line.append(el('span','',t.label),el('span','',prob(t.prob)));top3.append(line);});right.append(top3);
 columns.append(left,right);article.append(columns);const note=el('section','reviewnote');note.append(badge('AI note · '+names[r.review.status],r.review.status));if(r.review.fields.length)note.append(el('span','small','  Check: '+r.review.fields.join(', ')));note.append(el('p','',r.review.note),el('div','small','Qualitative caption-only observation; not a human-verified correction.'));article.append(note);return article;}
function render(){const f={search:$('search').value,platform:$('platform').value,category:$('category').value,review:$('review').value,flag:$('flag').value};const selected=rows.filter(r=>matches(r,f));const sort=$('sort').value;if(sort==='confidence')selected.sort((a,b)=>a.prediction.category_confidence-b.prediction.category_confidence);if(sort==='tokens')selected.sort((a,b)=>b.prediction.token_count_before_truncation-a.prediction.token_count_before_truncation);$('posts').replaceChildren(...selected.map(card));if(!selected.length)$('posts').append(el('div','empty','No captions match these filters.'));$('shown').textContent='Showing '+selected.length+' of '+rows.length+' captions';}
$('total').textContent=rows.length;$('flagged').textContent=rows.filter(r=>r.prediction.needs_review).length;$('truncated').textContent=rows.filter(r=>r.prediction.truncated).length;$('creators').textContent=new Set(rows.map(r=>r.prediction.creator_id)).size;
const counts={};rows.forEach(r=>counts[r.prediction.category]=(counts[r.prediction.category]||0)+1);Object.entries(counts).sort((a,b)=>b[1]-a[1]).forEach(([category,n])=>{const row=el('div','barrow'),track=el('div','track'),fill=el('div','fill');fill.style.width=(n/Math.max(...Object.values(counts))*100)+'%';track.append(fill);row.append(el('span','',category),track,el('b','',n));$('chart').append(row);});Object.keys(counts).sort().forEach(c=>{const o=el('option','',c);o.value=c;$('category').append(o);});
Object.entries(names).forEach(([key,name])=>{const n=rows.filter(r=>r.review.status===key).length,b=el('button','',name+' · '+n);b.onclick=()=>{$('review').value=key;render();$('shown').scrollIntoView({behavior:'smooth',block:'center'});};$('reviewCounts').append(b);});
$('emptyLabels').textContent=rows.filter(r=>!r.prediction.subject_tags.length).length+' /50 return no tags; '+rows.filter(r=>!r.prediction.editorial_format.length).length+' /50 return no editorial format. Empty predictions alone do not establish missing or incorrect annotations.';
$('lineage').textContent=JSON.stringify(payload.summary,null,2);['search','platform','category','review','flag','sort'].forEach(id=>$(id).addEventListener(id==='search'?'input':'change',render));$('reset').onclick=()=>{['search','platform','category','review','flag'].forEach(id=>$(id).value='');$('sort').value='original';render();};render();
</script></body></html>"""


def main():
    a = argparse.ArgumentParser(description=__doc__)
    for n in ("predictions", "sample-root", "observations", "output-root"):
        a.add_argument("--" + n, type=Path, required=True)
    args = a.parse_args()
    verified(args.sample_root)
    with args.predictions.open(newline="") as f:
        predictions = [
            Output01Row.model_validate(
                {k: json.loads(v) for k, v in row.items()}
            ).model_dump(mode="json")
            for row in csv.DictReader(f)
        ]
    with (args.sample_root / "captions_review.csv").open(newline="") as f:
        metadata = {r["post_id"]: r for r in csv.DictReader(f)}
    originals = {
        r["post_id"]: r
        for r in map(
            json.loads,
            (args.sample_root / "captions_25_instagram_25_youtube.jsonl")
            .read_text()
            .splitlines(),
        )
    }
    notes = json.loads(args.observations.read_text())
    if len(notes) != len(predictions):
        raise ValueError("review notes count mismatch")
    asset = json.loads(
        (ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text()
    )
    rows = joined_records(predictions, originals, metadata, asset, notes)
    summary = {
        "rows": len(rows),
        "platform_counts": dict(Counter(r["platform"] for r in rows)),
        "model_statuses": dict(Counter(r["prediction"]["record_status"] for r in rows)),
        "model_low_confidence_rows": [
            r["number"] for r in rows if r["prediction"]["needs_review"]
        ],
        "truncated_rows": [r["number"] for r in rows if r["prediction"]["truncated"]],
        "ai_qualitative_note_counts": dict(
            Counter(r["review"]["status"] for r in rows)
        ),
        "high_confidence_inspection_rows": [
            r["number"]
            for r in rows
            if r["review"]["status"] == "inspect"
            and r["prediction"]["category_confidence"] >= 0.95
        ],
        "empty_tag_predictions": sum(not r["prediction"]["subject_tags"] for r in rows),
        "empty_format_predictions": sum(
            not r["prediction"]["editorial_format"] for r in rows
        ),
        "prediction_csv_sha256": digest(args.predictions),
        "source_jsonl_sha256": digest(
            args.sample_root / "captions_25_instagram_25_youtube.jsonl"
        ),
        "model_versions": sorted({r["prediction"]["model_version"] for r in rows}),
        "prediction_run_ids": sorted(
            {r["prediction"]["prediction_run_id"] for r in rows}
        ),
        "caption_join_and_model_input_hashes_verified": True,
        "human_gold_available": False,
        "formal_accuracy_computed": False,
        "inference_or_DB_writes": False,
        "publication": False,
    }
    args.output_root.mkdir(parents=True, exist_ok=False, mode=0o700)
    (args.output_root / "BrandBridge_50_caption_prediction_review.html").write_text(
        render_page(rows, summary)
    )
    (args.output_root / "review_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    csv_file(
        args.output_root / "caption_prediction_review.csv",
        [
            {
                "row": r["number"],
                "platform": r["platform"],
                "provenance": r["provenance"],
                "post_id": r["prediction"]["post_id"],
                "caption": r["caption"],
                "category": r["prediction"]["category"],
                "subcategory": r["prediction"]["subcategory"],
                "tags": json.dumps(r["prediction"]["subject_tags"]),
                "editorial_format": json.dumps(r["prediction"]["editorial_format"]),
                "intent": r["prediction"]["intent"],
                "category_score": r["prediction"]["category_confidence"],
                "truncated": r["prediction"]["truncated"],
                "ai_note_status": r["review"]["status"],
                "ai_note": r["review"]["note"],
            }
            for r in rows
        ],
        [
            "row",
            "platform",
            "provenance",
            "post_id",
            "caption",
            "category",
            "subcategory",
            "tags",
            "editorial_format",
            "intent",
            "category_score",
            "truncated",
            "ai_note_status",
            "ai_note",
        ],
    )
    seal(args.output_root, summary)
    print(
        json.dumps(
            {
                "html": str(
                    (
                        args.output_root
                        / "BrandBridge_50_caption_prediction_review.html"
                    ).resolve()
                ),
                "summary": summary,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()

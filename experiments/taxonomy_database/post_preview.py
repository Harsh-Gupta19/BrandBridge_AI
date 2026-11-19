"""Standalone caption/annotation review page, selected read-only from the training DB."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import random
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from database import DATABASE, DESTINATION, PORT, env_values
from psycopg.rows import dict_row

from data import file_hash

SEED = "taxonomy_preview_150_v1_20261118"


def esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def pick_posts(candidates, size=150, allow_creator_repeats=False):
    """Category-spread, one post per creator, unique caption hashes; not a prevalence sample."""
    rng = random.Random(SEED)
    buckets = defaultdict(list)
    for row in candidates:
        buckets[row["category_id"]].append(row)
    for rows in buckets.values():
        rng.shuffle(rows)
    chosen = []
    creator_counts = Counter()
    creator_limit = 1
    hashes = set()
    languages = Counter()
    categories = sorted(buckets, key=lambda k: (len(buckets[k]), k))
    while len(chosen) < size:
        progressed = False
        for category in categories:
            available = [
                x
                for x in buckets[category]
                if creator_counts[x["creator_id"]] < creator_limit
                and x["caption_sha256"] not in hashes
            ]
            if not available:
                continue
            if (
                sum(
                    x["inclusion_source"] == "inferred_from_subcategory" for x in chosen
                )
                >= 15
            ):
                mapped = [
                    x
                    for x in available
                    if x["inclusion_source"] != "inferred_from_subcategory"
                ]
                if mapped:
                    available = mapped
            # Spread languages while including some inferred-parent examples where available.
            available.sort(
                key=lambda x: (
                    languages[x["language_id"]],
                    0 if x["inclusion_source"] == "inferred_from_subcategory" else 1,
                )
            )
            row = available[0]
            chosen.append(row)
            creator_counts[row["creator_id"]] += 1
            hashes.add(row["caption_sha256"])
            languages[row["language_id"]] += 1
            progressed = True
            if len(chosen) == size:
                break
        if not progressed:
            if allow_creator_repeats and any(
                x["caption_sha256"] not in hashes for x in candidates
            ):
                creator_limit += 1
                continue
            break
    if len(chosen) != size:
        raise ValueError(
            "Not enough distinct creators with eligible finalized public posts"
        )
    return chosen


def render(rows, terms):
    names = {(x["kind"], x["id"]): x["name"] for x in terms}

    def name(kind, value):
        return names.get((kind, value), value) if value else "Not assigned"

    def chips(values, kind=None):
        if values is None or values == [] or values == "":
            return '<span class="empty">Not assigned</span>'
        if not isinstance(values, list):
            values = [values]
        return "".join(
            '<span class="chip">' + esc(name(kind, v) if kind else v) + "</span>"
            for v in values
        )

    def feature(label, value, weak=False):
        return (
            '<div class="feature"><dt>'
            + esc(label)
            + ('</dt><dd class="weak">' if weak else "</dt><dd>")
            + esc(value if value not in [None, ""] else "Not assigned")
            + "</dd></div>"
        )

    categories = sorted({name("category", r["category_id"]) for r in rows})
    languages = sorted({name("language", r["language_id"]) for r in rows})
    cards = []
    for number, row in enumerate(rows, 1):
        category = name("category", row["category_id"])
        language = name("language", row["language_id"])
        caption = row["caption"]
        assert hashlib.sha256(caption.encode()).hexdigest() == row["caption_sha256"]
        inferred = row["inclusion_source"] == "inferred_from_subcategory"
        sources = row["field_metadata"]
        mapping = row["mapping_metadata"]
        original = row["original_labels"]
        sub = name("subcategory", row["subcategory_id"])
        secondary = name("category", row["secondary_category_id"])
        if row["secondary_subcategory_id"]:
            secondary += " / " + name("subcategory", row["secondary_subcategory_id"])
        tags = row["hashtags"] or []
        hashtags = chips(["#" + str(t).lstrip("#") for t in tags])
        source_rows = "".join(
            "<tr><td>"
            + esc(k)
            + "</td><td>"
            + esc(json.dumps(v, ensure_ascii=False))
            + "</td></tr>"
            for k, v in sources.items()
        )
        metadata = {
            "Post ID": str(row["post_id"]),
            "Creator ID": str(row["creator_id"]),
            "Caption SHA-256": row["caption_sha256"],
            "Taxonomy": row["taxonomy_id"],
            "Partition": row["partition"],
            "Data provenance": row["data_provenance"],
            "Original v1 database category": original.get("v1_category"),
            "Original v2 database category": original.get("v2_features", {}).get(
                "category"
            ),
            "Original v1 AI category": (original.get("v1_ai_annotation") or {}).get(
                "category"
            ),
            "Category mapping source": mapping.get("category_source"),
            "Subcategory mapping method": mapping.get("subcategory_method"),
            "Commercial label status": mapping.get("commercial_intent_status"),
            "Relabel pool": mapping.get("relabel_pool"),
        }
        details = "".join(feature(k, v) for k, v in metadata.items())
        card = f'''<article class="post" data-platform="{esc(row["platform"])}" data-category="{esc(category)}" data-language="{esc(language)}" data-inferred="{"yes" if inferred else "no"}">
<div class="card-top"><span class="number">{number:03d}</span><div><h2>{esc(row["display_name"])}</h2><div class="muted">{esc(row["platform"])} · {esc(row["media_type"] or "Post")} · public-observable</div></div><span class="pill">{esc(category)}</span></div>
<div class="caption-wrap"><div class="section-label">Original caption</div><div class="caption" id="caption-{number}">{esc(caption)}</div><button class="caption-toggle" type="button" aria-expanded="false" aria-controls="caption-{number}">Show full caption</button></div>
<div class="annotation-head">Saved annotations <span class="badge {"inferred" if inferred else ""}">{"Inferred parent" if inferred else "Mapped v2 category"}</span></div>
<dl class="features">{feature("Category", category)}{feature("Subcategory", sub)}{feature("Secondary category / subcategory", secondary)}{feature("Language group", language)}{feature("Language detail", row["language_detail"])}{feature("Writing script", row["script"])}{feature("Intent", name("intent", row["intent_id"]))}{feature("Commercial intent · weak label", name("commercial_intent", row["commercial_intent_id"]), True)}{feature("Original style", row["original_style"])}{feature("Original purpose", row["original_purpose"])}{feature("Intended interest audience", row["intended_audience"])}{feature("Original sponsorship field", row["organic_or_sponsored"])}</dl>
<div class="tag-section"><div class="section-label">Specific topics</div>{chips(row["topics"])}</div>
<div class="tag-section"><div class="section-label">Controlled subject tags · rule-mapped</div>{chips(row["subject_tag_ids"], "subject_tag")}</div>
<div class="tag-section"><div class="section-label">Editorial formats · rule-mapped</div>{chips(row["editorial_format_ids"], "editorial_format")}</div>
<details class="hashtags"><summary>Hashtags <span class="muted">{len(tags)} occurrences</span></summary><div class="tag-section">{hashtags}</div></details>
<details class="audit"><summary>IDs, original categories & label sources</summary><dl class="features">{details}</dl><div class="table-scroll"><table><thead><tr><th>Feature</th><th>Saved source metadata</th></tr></thead><tbody>{source_rows}</tbody></table></div></details>
</article>'''
        cards.append(card)
    options = lambda values: "".join(
        '<option value="' + esc(v) + '">' + esc(v) + "</option>" for v in values
    )
    page = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="light"><title>BrandBridge · __POST_COUNT__ annotated posts</title>
<style>
:root{--ink:#18313b;--muted:#60747c;--line:#d9e3e5;--accent:#14695e;--paper:#fff;--bg:#f1f5f4}*{box-sizing:border-box}body{margin:0;font:15px/1.55 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:var(--bg);color:var(--ink)}header{background:#143d3a;color:#fff;padding:38px max(24px,calc((100vw - 1120px)/2));border-bottom:5px solid #b7d68b}.eyebrow{text-transform:uppercase;letter-spacing:.16em;font-size:12px;color:#c9dfd7}h1{font-size:clamp(28px,5vw,42px);line-height:1.15;margin:12px 0}header p{max-width:820px;color:#dfebe6}.stats{display:flex;gap:32px;flex-wrap:wrap;margin-top:24px}.stats strong{display:block;font-size:25px}.stats span{font-size:12px;color:#c9dfd7}main{max-width:1120px;margin:24px auto;padding:0 20px 50px}.notice{border:1px solid #d4e1ce;background:#f5f9ee;padding:16px 20px;border-radius:12px;margin-bottom:20px}.toolbar{position:sticky;top:0;z-index:5;padding:15px;background:rgba(241,245,244,.97);border:1px solid var(--line);border-radius:12px;box-shadow:0 4px 20px #173b3310;display:grid;grid-template-columns:2fr 1fr 1fr 1fr 1fr auto;gap:12px;align-items:end}label{font-size:12px;font-weight:650;display:block}input,select,button{font:inherit}input,select{display:block;width:100%;margin-top:5px;padding:10px;border:1px solid #bacbca;border-radius:7px;color:var(--ink);background:#fff;min-width:0}button{cursor:pointer;border:1px solid #bacbca;border-radius:7px;padding:10px 14px;background:#fff;color:var(--accent)}button:hover{background:#eaf3ed}button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #a2c989;outline-offset:2px}#result-count{margin:18px 0;color:var(--muted)}.post{background:var(--paper);border:1px solid var(--line);border-radius:15px;margin:0 0 23px;overflow:hidden;box-shadow:0 5px 18px #18313b06;content-visibility:auto;contain-intrinsic-size:auto 900px}.post[hidden]{display:none}.card-top{display:flex;align-items:center;gap:14px;padding:22px;border-bottom:1px solid var(--line)}h2{font-size:19px;line-height:1.3;margin:0 0 4px}.number{font-variant-numeric:tabular-nums;font-size:13px;color:var(--muted);background:#f1f5f4;border-radius:7px;padding:8px}.muted{font-size:12px;color:var(--muted)}.pill{margin-left:auto;background:#e8f3ef;color:#166353;border:1px solid #d1e7dc;padding:6px 11px;border-radius:30px;font-size:12px;font-weight:650}.caption-wrap{padding:22px;background:#fafcfb}.section-label{font-size:11px;text-transform:uppercase;letter-spacing:.08em;font-weight:750;color:var(--muted);margin-bottom:8px}.caption{white-space:pre-wrap;overflow-wrap:anywhere;max-height:11.8em;overflow:hidden;line-height:1.65;font-size:15px}.caption.expanded{max-height:none}.caption-toggle{margin-top:12px;font-size:12px;padding:5px 10px}.annotation-head{padding:18px 22px 0;font-size:15px;font-weight:750;display:flex;gap:12px;align-items:center}.badge{font-size:10px;font-weight:600;border-radius:5px;padding:3px 7px;background:#edf3f5;color:#4a6572}.inferred{background:#fff0d4;color:#805c11}.features{margin:0;padding:18px 22px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px 24px}.feature{min-width:0}dt{font-size:11px;color:var(--muted);margin-bottom:4px}dd{margin:0;font-size:14px;overflow-wrap:anywhere}.weak{color:#866218}.tag-section{padding:0 22px 18px}.chip{display:inline-block;padding:4px 9px;border:1px solid #dde7e4;border-radius:7px;background:#f6f9f8;margin:0 6px 6px 0;font-size:12px;overflow-wrap:anywhere;max-width:100%}.empty{font-size:12px;color:var(--muted);font-style:italic}details{border-top:1px solid var(--line)}summary{cursor:pointer;padding:14px 22px;font-size:12px;font-weight:650}.hashtags .tag-section{padding-top:5px;max-height:350px;overflow:auto}.audit{background:#fbfcfc}.table-scroll{overflow:auto;padding:0 22px 22px}table{border-collapse:collapse;width:100%;font-size:11px}th,td{padding:9px;border:1px solid var(--line);text-align:left;overflow-wrap:anywhere}footer{color:var(--muted);font-size:12px;margin-top:25px}#empty{padding:50px;text-align:center;background:#fff;border-radius:12px}[hidden]{display:none!important}@media(max-width:850px){.toolbar{grid-template-columns:1fr 1fr;position:static}.toolbar label:first-child{grid-column:1/-1}.features{grid-template-columns:repeat(2,minmax(0,1fr))}.pill{max-width:150px;text-align:center}}@media(max-width:480px){.features{grid-template-columns:1fr}.card-top{flex-wrap:wrap}.pill{margin-left:0}.stats{gap:20px}main{padding:0 12px}.toolbar{grid-template-columns:1fr}.toolbar label:first-child{grid-column:auto}}@media print{.toolbar,.caption-toggle{display:none}.caption{max-height:none}.post{content-visibility:visible;break-inside:avoid;box-shadow:none}header{background:white;color:#18313b}header p,.eyebrow,.stats span{color:#60747c}}
</style></head><body>
<header><div class="eyebrow">BrandBridge / taxonomy database / review sample</div><h1>__POST_COUNT__ posts. __CREATOR_COUNT__ different creators.</h1><p>Read the original caption beside its saved labels. This offline page uses public-observable posts with finalized earlier annotations, mapped to your proposed taxonomy.</p><div class="stats"><div><strong>__POST_COUNT__</strong><span>posts / __CREATOR_COUNT__ distinct creators</span>__PLATFORM_STATS__</div><div><strong>__CATEGORY_COUNT__</strong><span>category outcomes represented</span></div><div><strong>__LANGUAGE_COUNT__</strong><span>language groups represented</span></div><div><strong>__INFERRED_COUNT__</strong><span>inferred-parent examples</span></div></div></header>
<main><div class="notice"><strong>How to read these labels.</strong> Saved AI annotations and workbook mappings are shown as they exist; no new labels were generated. Subject tags, editorial formats and commercial intent include rule-based/weak labels. “Finalized earlier” does not mean every new mapped field is human-verified. Missing fields say “Not assigned.” Category-spread selection is for browsing, not measuring prevalence. Protected/test posts and synthetic posts are excluded.</div>
<section class="toolbar" aria-label="Filter posts"><label>Search captions, creators or labels<input id="search" type="search" placeholder="Try skincare, recipe, Hindi…"></label><label>Platform<select id="platform"><option value="">All platforms</option>__PLATFORMS__</select></label><label>Category<select id="category"><option value="">All categories</option>__CATEGORIES__</select></label><label>Language<select id="language"><option value="">All languages</option>__LANGUAGES__</select></label><label>Category source<select id="source"><option value="">All sources</option><option value="no">Mapped v2 category</option><option value="yes">Inferred parent</option></select></label><button id="reset" type="button">Reset</button></section><div id="result-count" role="status" aria-live="polite">Showing __POST_COUNT__ of __POST_COUNT__ posts</div><div id="empty" hidden>No matching posts. Try clearing a filter.</div><section id="posts">__CARDS__</section><footer>Snapshot: 18 November 2026 · Taxonomy: user_taxonomy_zip_v1_0_20261118 · Full captions retained; expand a caption to read it all. Hashtags and audit details can be expanded. This file needs no server or internet connection.</footer></main>
<script>
'use strict';const cards=Array.from(document.querySelectorAll('.post'));const search=document.getElementById('search'),category=document.getElementById('category'),language=document.getElementById('language'),source=document.getElementById('source'),platform=document.getElementById('platform');const texts=cards.map(c=>c.textContent.toLocaleLowerCase());function filter(){const query=search.value.trim().toLocaleLowerCase();let shown=0;cards.forEach((c,i)=>{const ok=(!query||texts[i].includes(query))&&(!category.value||c.dataset.category===category.value)&&(!language.value||c.dataset.language===language.value)&&(!source.value||c.dataset.inferred===source.value)&&(!platform.value||c.dataset.platform===platform.value);c.hidden=!ok;if(ok)shown++;});document.getElementById('result-count').textContent=`Showing ${shown} of ${cards.length} posts`;document.getElementById('empty').hidden=shown!==0;}[search,category,language,source,platform].forEach(e=>e.addEventListener(e===search?'input':'change',filter));document.getElementById('reset').addEventListener('click',()=>{search.value='';category.value='';language.value='';source.value='';platform.value='';filter();});document.querySelectorAll('.caption-toggle').forEach(b=>b.addEventListener('click',()=>{const c=document.getElementById(b.getAttribute('aria-controls'));const expanded=c.classList.toggle('expanded');b.setAttribute('aria-expanded',String(expanded));b.textContent=expanded?'Collapse caption':'Show full caption';}));
</script></body></html>"""
    platform_names = {"INSTAGRAM": "Instagram", "YOUTUBE": "YouTube"}
    platform_counts = Counter(r["platform"] for r in rows)
    replacements = {
        "__POST_COUNT__": str(len(rows)),
        "__CREATOR_COUNT__": str(len({str(r["creator_id"]) for r in rows})),
        "__PLATFORMS__": "".join(
            '<option value="'
            + esc(k)
            + '">'
            + esc(platform_names.get(k, k))
            + " ("
            + str(v)
            + ")</option>"
            for k, v in sorted(platform_counts.items())
        ),
        "__PLATFORM_STATS__": "".join(
            "<div><strong>"
            + str(v)
            + "</strong><span>"
            + esc(platform_names.get(k, k))
            + " captions</span></div>"
            for k, v in sorted(platform_counts.items())
        ),
        "__CATEGORY_COUNT__": str(len(categories)),
        "__LANGUAGE_COUNT__": str(len(languages)),
        "__INFERRED_COUNT__": str(
            sum(r["inclusion_source"] == "inferred_from_subcategory" for r in rows)
        ),
        "__CATEGORIES__": options(categories),
        "__LANGUAGES__": options(languages),
        "__CARDS__": "\n".join(cards),
    }
    # Replace fixed template tokens before inserting caption-bearing cards.
    for key in [
        "__POST_COUNT__",
        "__CREATOR_COUNT__",
        "__PLATFORMS__",
        "__PLATFORM_STATS__",
        "__CATEGORY_COUNT__",
        "__LANGUAGE_COUNT__",
        "__INFERRED_COUNT__",
        "__CATEGORIES__",
        "__LANGUAGES__",
    ]:
        page = page.replace(key, replacements[key])
    return page.replace("__CARDS__", replacements["__CARDS__"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--destination", type=Path, required=True)
    args = ap.parse_args()
    dest = args.destination.resolve()
    assert dest == DESTINATION.resolve()
    secret = env_values(dest / ".env.training")
    conn = psycopg.connect(
        host="127.0.0.1",
        port=PORT,
        user="training_reader",
        password=secret["TRAINING_READER_PASSWORD"],
        dbname=DATABASE,
        row_factory=dict_row,
    )
    assert (
        conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"]
        == "on"
    )
    # One deterministic candidate per creator/category/language before diversified selection.
    query = """WITH candidates AS (
 SELECT e.*,c.display_name,s.platform,p.media_type,p.organic_or_sponsored,
 row_number() OVER(PARTITION BY e.creator_id,e.category_id,e.language_id ORDER BY md5(e.post_id::text || %s)) AS rank
 FROM annotation.training_examples e
 JOIN public.creator_profiles c ON c.id=e.creator_id
 JOIN public.creator_content_items p ON p.id=e.post_id
 LEFT JOIN public.social_accounts s ON s.id=p.social_account_id
 JOIN splits.creator_role r ON r.creator_id=e.creator_id
 WHERE e.status='imported_finalized' AND e.data_provenance='PUBLIC_OBSERVABLE' AND r.role='pool')
 SELECT * FROM candidates WHERE rank=1 ORDER BY category_id,creator_id,language_id"""
    candidates = conn.execute(query, (SEED,)).fetchall()
    terms = conn.execute(
        "SELECT kind,id,name FROM annotation.content_taxonomy_terms WHERE taxonomy_id=%s",
        ("user_taxonomy_zip_v1_0_20261118",),
    ).fetchall()
    rows = pick_posts(candidates)
    conn.close()
    assert len({str(r["creator_id"]) for r in rows}) == 150
    assert all(
        r["data_provenance"] == "PUBLIC_OBSERVABLE"
        and r["status"] == "imported_finalized"
        for r in rows
    )
    out = dest / "preview"
    out.mkdir(exist_ok=True)
    page = out / "BrandBridge_150_annotated_posts.html"
    page.write_text(render(rows, terms), encoding="utf-8")
    proof = {
        "created_at": datetime.now(UTC).isoformat(),
        "posts": 150,
        "distinct_creators": 150,
        "seed": SEED,
        "selection": "category-spread, diverse language groups, one post per creator, unique captions; public-observable and earlier-finalized only",
        "category_counts": dict(Counter(r["category_id"] for r in rows)),
        "language_counts": dict(Counter(r["language_id"] for r in rows)),
        "category_source_counts": dict(Counter(r["inclusion_source"] for r in rows)),
        "synthetic_posts": 0,
        "protected_posts": 0,
        "database_writes": False,
        "new_annotations": False,
        "html_sha256": file_hash(page),
        "exposed_posts": [
            {
                "post_id": str(r["post_id"]),
                "creator_id": str(r["creator_id"]),
                "caption_sha256": r["caption_sha256"],
            }
            for r in rows
        ],
    }
    (out / "preview_manifest.json").write_text(json.dumps(proof, indent=2) + "\n")
    print(json.dumps({k: v for k, v in proof.items() if k != "exposed_posts"}))
    print(str(page))


if __name__ == "__main__":
    main()

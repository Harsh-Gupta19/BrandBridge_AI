"""Local-only candidate summary and blind, browser-local pilot annotation page."""

import hashlib
import html
import json
from pathlib import Path


def policy():
    return {
        "version": "label_repair_rules_v1.1-draft-r2",
        "taxonomy_version": "v1.0",
        "annotation_version": "v1.1",
        "state": "proposed_not_applied",
        "category_labels_changed": False,
        "review_assumption": "All filled labels accepted as human-reviewed by user assumption; original evidence/provenance remains unchanged. Do not call assumption independently verified human gold.",
        "empty_policy": {
            "67276_finalized": "reviewed_unknown",
            "28601_other": "unfilled",
            "empty_means_none_apply": False,
        },
        "filled_values_protected": True,
        "pilot_acceptance": {
            "minimum_examples_per_rule": 20,
            "minimum_agreement": 0.90,
            "required_agreements_at_20": 18,
            "reviewer": "human, blinded to suggestions and baseline labels",
            "failure_action": "defer rule; do not overwrite accepted filled labels",
        },
        "priority": [
            "annotation status and empty-field masks",
            "coverage and targeted missing-label assessment",
            "optional definition diagnostics",
        ],
        "time_box": "One diagnostic pilot and one adjudication; existing filled labels are not repair targets under the fixed policy.",
        "test_application": "After status/mask contract freeze, mechanically apply to a separate internal-Test label copy; preserve historical labels/results and do not tune on Test.",
        "rules": {
            "poetry_mapping": "Previous mapping concerns are optional diagnostics only. Preserve filled Poetry and Performance labels.",
            "narrative_mapping": "Preserve filled Story narration and other format labels; no semantic remapping.",
            "cross_category_tag_origin": "Preserve filled tags and source provenance. Empty tags are reviewed_unknown or unfilled, never negative examples.",
            "catchall_mapping": "Preserve filled catch-all subcategories; blank subcategory is unknown/unfilled rather than Other.",
            "tag_completeness": "No empty tag/style field is a known-empty set, including direct AI, topic-assessed or finalized records. Exclude empty heads from training/evaluation. Do not infer a new policy for omitted labels inside a nonempty set.",
            "review_to_inform": "Definitions only; no intent relabelling in v1.1. Preserve filled intent labels.",
            "direct_ai_controls": "Historical source remains recorded; filled labels have the same user-assumed review status as other filled labels. Empty fields get no exception.",
        },
        "training_gate": "Rebuild per-head known/eligibility/element masks in a new snapshot before retraining. Keep reviewed_unknown distinct from unfilled. Do not invent negatives; establish explicit negative assessments separately if needed.",
        "scope": "No automatic semantic label repair; Train/validation diagnostics only; Test aggregate metadata only at this stage; external unseen excluded.",
    }


def encode(value):
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace("&", "\\u0026")
    )


def build_pages(out, summary, blind, tax):
    out = Path(out)
    paragraphs = [
        "<h1>BrandBridge · revised annotation-status plan</h1>",
        "<p><b>Proposals only. No labels, masks, splits, database or model were changed.</b></p>",
        "<p>All 95,877 selected rows were audited through caption-free metadata. Only selected Train/validation pilot captions were opened. Internal-Test captions, model predictions and external unseen data were not read.</p>",
        "<p>The earlier semantic-repair pilot is optional diagnostics only. Filled values stay accepted; no semantic overwrite is proposed.</p>",
        "<p>Reference labels and sample-selection groups are deliberately absent from the blind page. The separate pilot_reference_labels_private.json is for later unblinding.</p>",
        "<h2>Per-head coverage under the fixed policy</h2><table><tr><th>Output</th><th>Filled / accepted</th><th>Reviewed unknown</th><th>Unfilled</th></tr>"
        + "".join(
            "<tr><td>"
            + html.escape(h)
            + "</td><td>"
            + str(c["filled_assumed_human_reviewed"])
            + "</td><td>"
            + str(c["reviewed_unknown"])
            + "</td><td>"
            + str(c["unfilled"])
            + "</td></tr>"
            for h, c in summary["per_head_annotation_states"].items()
        )
        + "</table>",
        "<h2>Historical diagnostic groups (overlapping; not repair instructions)</h2><table><tr><th>Rule / control</th><th>Usable Train + validation posts</th></tr>"
        + "".join(
            "<tr><td>" + html.escape(k) + "</td><td>" + str(v) + "</td></tr>"
            for k, v in summary["development_candidate_counts"].items()
        )
        + "</table>",
        "<p>Taxonomy v1.0 remains fixed. Proposed annotation version: v1.1. Filled labels are protected under the user assumption. Empty fields mean reviewed_unknown or unfilled. No semantic label remapping is proposed. Intent is definitions-only. Pilot is a challenge sample, not a prevalence estimate.</p>",
        "<h2>Verified counts</h2><pre>"
        + html.escape(
            json.dumps(
                {
                    k: v
                    for k, v in summary.items()
                    if k
                    not in (
                        "source_files",
                        "workbook_metadata_hashes",
                        "cross_category_original_subcategories",
                    )
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        + "</pre>",
        "<h2>Proposed repair policy</h2>"
        + "".join(
            "<h3>" + html.escape(k) + "</h3><p>" + html.escape(v) + "</p>"
            for k, v in policy()["rules"].items()
        ),
        "<h2>Optional future diagnostic review</h2><ol><li>Use the blind page, one caption at a time. Choose only labels supported by the text and hashtags.</li><li>Mark unknown/insufficient context rather than guessing. Explicitly distinguish partial assessment from fully assessed none-apply.</li><li>Enter a reviewer name. Save a local draft, then export JSON periodically; file pages may have browser-storage limitations.</li><li>Review unresolved cases and the proposed rule counts before applying any repaired dataset version.</li></ol>",
        "<h2>Important limits</h2><p>All empty tag/style fields are unknown or unfilled, including direct AI records. Existing filled values remain accepted. Original provenance is preserved; assumed human review is not independently evidenced human gold. Training masks must be versioned and rebuilt before reuse.</p>",
        "<p>No accuracy metric was recomputed. Fixed-74 and non-catch-all diagnostics are a later reporting task, not a reason to remove catch-alls now.</p>",
    ]
    doc = (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Label repair audit</title><style>body{font:16px/1.6 system-ui;max-width:1050px;margin:36px auto;padding:20px;color:#19304b;background:#f4f7fb}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:20px;border:1px solid #dbe3ed}h1,h2{color:#075e65}a{color:#075e65}</style></head><body>'
        + "".join(paragraphs)
        + "</body></html>"
    )
    (out / "label_repair_candidate_report.html").write_text(doc)
    # Blind payload contains no old labels, rule-group membership or model outputs.
    vocabulary = {
        k: []
        for k in (
            "category",
            "subcategory",
            "subject_tag",
            "editorial_format",
            "intent",
        )
    }
    trainable = {k: {t["id"] for t in v} for k, v in tax["label_indexes"].items()}
    for term in tax["terms"]:
        k = term["kind"]
        if k in vocabulary and term["id"] in trainable[k]:
            vocabulary[k].append(
                {name: term[name] for name in ("id", "name", "parent_id")}
            )
    payload = {
        "rows": blind,
        "vocabulary": vocabulary,
        "policy": policy(),
        "version": "blind_repair_pilot_v1",
        "snapshot": summary["snapshot_manifest_sha256"],
        "pilot_identity": hashlib.sha256(
            encode({"ids": [r["post_id"] for r in blind], "policy": policy()}).encode()
        ).hexdigest(),
    }
    (out / "pilot_blind_review.html").write_text(
        PILOT.replace("__PAYLOAD__", encode(payload))
    )


PILOT = r"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BrandBridge · blind label review pilot</title><style>
*{box-sizing:border-box}body{font:16px/1.6 system-ui;color:#18314a;background:#f2f6fa;margin:0}header{background:#132940;color:white;padding:20px}main{max-width:1180px;margin:auto;padding:22px}h1{margin:0;font-size:27px}h2{font-size:20px}button,input,select,textarea{font:inherit;padding:9px;border:1px solid #b8c6d5;border-radius:5px}button{cursor:pointer;background:white;color:#075e65}button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #1599ab}select,input,textarea{width:100%}select[multiple]{height:165px}label{display:block;margin:10px 0;font-weight:600}.small{font-size:14px;color:#52647b}.notice{background:#e0eff3;padding:15px;border-left:4px solid #08757b}.toolbar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:18px 0}.toolbar button{min-width:100px}.toolbar input{width:100px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:20px}.panel{background:white;border:1px solid #dbe3ed;padding:20px;border-radius:9px}.caption{white-space:pre-wrap;overflow-wrap:anywhere;max-height:650px;overflow:auto}.field{border-top:1px solid #dbe3ed;margin-top:15px;padding-top:5px}.hint{font-size:14px;font-weight:400;color:#52647b}.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}.error{color:#b01b31;white-space:pre-wrap}.ok{color:#075e65}details{margin:15px 0}textarea{min-height:110px}.primary{background:#075e65;color:white}.bottom{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}.progress{font-weight:700}pre{white-space:pre-wrap;font:14px/1.5 monospace}@media(max-width:800px){.grid{grid-template-columns:1fr}.row{grid-template-columns:1fr}}
</style></head><body><header><h1>BrandBridge · blind repair pilot</h1><div>140 development captions · no model predictions or existing labels shown</div></header><main>
<div class="notice">Judge the <b>caption and hashtags only</b>; do not guess the video. Existing filled labels remain accepted. This optional diagnostic page does not overwrite them. Unknown is allowed. A fully assessed empty set is different from an unreviewed field. This page creates browser-local drafts only; it never updates a database.</div>
<div class="toolbar"><button id="previous">Previous</button><span id="position" class="progress"></span><button id="next">Next</button><label>Go to <input id="jump" type="number" min="1" max="140" value="1"></label><span id="progress"></span></div>
<div class="grid"><section class="panel"><h2 id="captionTitle"></h2><div id="caption" class="caption"></div><div id="metadata" class="small"></div><details><summary>Stored hashtags</summary><pre id="hashtags"></pre></details><details><summary>Draft label rules and vocabulary</summary><div id="guidance"></div></details></section>
<section class="panel"><label>Reviewer name<input id="reviewer" placeholder="Enter your name before marking complete"></label><div class="small">Blank fields default to not reviewed. For multi-select lists, use Cmd/Ctrl-click. IDs are saved; names are for readability.</div><div id="fields"></div><label>Notes / ambiguity<textarea id="note"></textarea></label><div class="bottom"><button id="save">Save draft</button><button id="complete" class="primary">Mark this review complete</button></div><div id="message" role="status"></div></section></div>
<div class="bottom"><button id="export">Export all review JSON</button><button id="exportCurrent">Export current review JSON</button></div><p class="small">Export periodically and keep the JSON private. Browser storage is best-effort and can be cleared; exported files are your durable copy. No labels are imported automatically. Do not open the separate reference-label file until blind review is finished.</p>
<script type="application/json" id="payload">__PAYLOAD__</script><script>
'use strict';const P=JSON.parse(document.getElementById('payload').textContent),rows=P.rows,V=P.vocabulary;
const heads=['category','subcategory','subject_tags','editorial_format','intent'],kinds={subject_tags:'subject_tag'};const $=id=>document.getElementById(id);let index=0;const key='brandbridge_repair_'+P.snapshot+'_'+P.pilot_identity;let drafts={};try{drafts=JSON.parse(localStorage.getItem(key)||'{}')}catch(e){}
function el(tag,text){const x=document.createElement(tag);if(text!==undefined)x.textContent=text;return x;}
function option(value,label){const o=el('option',label);o.value=value;return o;}
function blank(){return {post_id:rows[index].post_id,reviewer:'',review_status:'draft',assessment:Object.fromEntries(heads.map(h=>[h,'not_reviewed'])),labels:{category:null,subcategory:null,subject_tags:[],editorial_format:[],intent:null},explicit_negative_tag_ids:[],explicit_negative_format_ids:[],note:''};}
function pick(id,values){const s=el('select');s.id=id;s.multiple=true;values.forEach(t=>{let label=t.name;if(t.parent_id){const p=V.category.find(c=>c.id===t.parent_id);label=(p?p.name+' > ':'')+label;}else if(id.includes('subject_tags'))label+=' [cross-cutting]';s.append(option(t.id,label));});return s;}
function render(){const d=drafts[rows[index].post_id]||blank();$('captionTitle').textContent='Caption '+(index+1);$('caption').textContent=rows[index].caption||'(empty)';$('metadata').textContent=rows[index].platform+' · '+rows[index].provenance+' · '+rows[index].split+' · '+rows[index].post_id;$('hashtags').textContent=JSON.stringify(rows[index].stored_hashtags||[],null,2);$('position').textContent=(index+1)+' / '+rows.length;$('jump').value=index+1;$('reviewer').value=d.reviewer||'';$('note').value=d.note||'';$('message').textContent='';$('fields').replaceChildren();
 heads.forEach(h=>{const box=el('div');box.className='field';box.append(el('h2',h.replaceAll('_',' ')));const state=el('select');state.id='state_'+h;const states=['not_reviewed','assigned','insufficient_context'];if(h!=='category')states.push('assessed_absent');if(h==='subject_tags'||h==='editorial_format')states.splice(1,1,'partially_assessed','fully_assessed');states.forEach(s=>state.append(option(s,s.replaceAll('_',' '))));state.value=d.assessment[h];const lbl=el('label','Assessment state');lbl.append(state);box.append(lbl);const vocab=V[kinds[h]||h];let values;if(h==='subject_tags'||h==='editorial_format'){values=pick('label_'+h,vocab);Array.from(values.options).forEach(o=>o.selected=(d.labels[h]||[]).includes(o.value));}else{values=el('select');values.id='label_'+h;values.append(option('','No label selected'));vocab.forEach(t=>{const parent=V.category.find(c=>c.id===t.parent_id);values.append(option(t.id,(parent?parent.name+' > ':'')+t.name));});values.value=d.labels[h]||'';}const labels=el('label','Supported label(s)');labels.append(values);box.append(labels);
 if(h==='subject_tags'||h==='editorial_format'){const negative=pick('negative_'+h,vocab);const saved=h==='subject_tags'?d.explicit_negative_tag_ids:d.explicit_negative_format_ids;Array.from(negative.options).forEach(o=>o.selected=(saved||[]).includes(o.value));const nl=el('label','Explicitly assessed absent (optional for partial assessment)');nl.append(negative);box.append(nl);const hint=el('p','Fully assessed means you inspected the entire applicable label scope. For tags, scope is the selected true category plus cross-cutting tags; with no category, only cross-cutting negatives are established. Existing empty source fields always mean unknown/unfilled. Any new explicit negative decision here is separate new evidence, never inferred from source emptiness.');hint.className='hint';box.append(hint);}$('fields').append(box);});
 $('progress').textContent=Object.values(drafts).filter(d=>d.review_status==='user_marked_complete').length+' marked complete';}
function selected(id){return Array.from($(id).selectedOptions).map(o=>o.value);}
function collect(){const d=blank();d.reviewer=$('reviewer').value.trim();d.note=$('note').value;heads.forEach(h=>{d.assessment[h]=$('state_'+h).value;d.labels[h]=(h==='subject_tags'||h==='editorial_format')?selected('label_'+h):$('label_'+h).value||null;});d.explicit_negative_tag_ids=selected('negative_subject_tags');d.explicit_negative_format_ids=selected('negative_editorial_format');d.tag_scope={category_id:d.labels.category,cross_cutting_included:true};d.policy_version=P.policy.version;return d;}
function validate(d){const errors=[];if(!d.reviewer)errors.push('Enter a reviewer name.');heads.forEach(h=>{const a=d.assessment[h],v=d.labels[h],multi=Array.isArray(v);if(a==='not_reviewed')errors.push(h+': choose an assessment state.');if(a==='assigned'&&!v)errors.push(h+': assigned requires a label.');if(['assessed_absent','insufficient_context'].includes(a)&&(multi?v.length:v))errors.push(h+': clear unsupported labels or change assessment state.');});
 if(d.labels.editorial_format.length>2)errors.push('At most2 editorial formats.');for(const h of ['subject_tags','editorial_format']){const negatives=h==='subject_tags'?d.explicit_negative_tag_ids:d.explicit_negative_format_ids;if(d.labels[h].some(x=>negatives.includes(x)))errors.push(h+': a label cannot be both present and absent.');if(d.assessment[h]==='partially_assessed'&&!d.labels[h].length&&!negatives.length)errors.push(h+': partial assessment requires at least one explicit decision.');if(['not_reviewed','insufficient_context'].includes(d.assessment[h])&&negatives.length)errors.push(h+': clear explicit negatives for unknown assessment.');}
 const cat=d.assessment.category==='assigned'?d.labels.category:null;for(const h of ['subcategory','subject_tags']){const values=Array.isArray(d.labels[h])?d.labels[h]:d.labels[h]?[d.labels[h]]:[];for(const id of values){const t=V[kinds[h]||h].find(t=>t.id===id);if(t.parent_id&&t.parent_id!==cat)errors.push(h+': '+t.name+' does not match the assigned category.');}}for(const id of d.explicit_negative_tag_ids){const t=V.subject_tag.find(t=>t.id===id);if(t.parent_id&&t.parent_id!==cat)errors.push('Tag negative outside assigned category scope: '+t.name);}return errors;}
function persist(complete){const d=collect();const prior=drafts[d.post_id];if(!complete&&prior&&prior.review_status==='user_marked_complete'&&JSON.stringify({...prior,review_status:'draft'})===JSON.stringify(d))d.review_status='user_marked_complete';if(complete){const errors=validate(d);if(errors.length){$('message').className='error';$('message').textContent=errors.join('\n');return false;}d.review_status='user_marked_complete';}drafts[d.post_id]=d;let stored=true;try{localStorage.setItem(key,JSON.stringify(drafts));}catch(e){stored=false;}$('message').className='ok';$('message').textContent=stored?(complete?'Marked complete in browser draft. Export JSON for durable storage.':'Draft saved locally.'):'Browser storage unavailable. Export JSON now to preserve your work.';$('progress').textContent=Object.values(drafts).filter(d=>d.review_status==='user_marked_complete').length+' marked complete';return true;}
function exportJSON(current){persist(false);const values=current?[drafts[rows[index].post_id]]:rows.map(r=>drafts[r.post_id]||{post_id:r.post_id,review_status:'not_reviewed'});const data={version:'blind_repair_pilot_review_v1',snapshot:P.snapshot,pilot_identity:P.pilot_identity,policy_version:P.policy.version,labels_not_imported:true,records:values};const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=el('a');a.href=url;a.download=current?'pilot_current_review.json':'pilot_all_reviews.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
$('previous').onclick=()=>{persist(false);index=Math.max(0,index-1);render();};$('next').onclick=()=>{persist(false);index=Math.min(rows.length-1,index+1);render();};$('jump').onchange=()=>{persist(false);index=Math.max(0,Math.min(rows.length-1,Number($('jump').value)-1||0));render();};$('save').onclick=()=>persist(false);$('complete').onclick=()=>persist(true);$('export').onclick=()=>exportJSON(false);$('exportCurrent').onclick=()=>exportJSON(true);Object.entries(P.policy.rules).forEach(([k,v])=>{$('guidance').append(el('h3',k.replaceAll('_',' ')),el('p',v));});render();
</script></body></html>"""

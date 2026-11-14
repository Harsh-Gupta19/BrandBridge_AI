"""Self-contained offline report; captions are inert data and DOM text is escaped."""

import json
from typing import Any


def safe_json(value: Any) -> str:
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render(payload: dict[str, Any]) -> str:
    return TEMPLATE.replace("REPORT_DATA_PLACEHOLDER", safe_json(payload))


TEMPLATE = r"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BrandBridge frozen category experiments</title>
<style>
body{font:15px system-ui,sans-serif;color:#172b40;background:#f6f8fc;margin:0;line-height:1.5}main{max-width:1500px;margin:auto;padding:26px}h1,h2{color:#153b63}section{background:white;border:1px solid #dce4ed;border-radius:10px;margin:20px 0;padding:20px}.notice{background:#fff5d8;padding:15px;border-left:5px solid #c89000}.scroll{overflow:auto;max-height:570px}table{border-collapse:collapse;width:100%;font-size:13px}th,td{border:1px solid #dce4ed;padding:7px;text-align:left;vertical-align:top}th{background:#e8eff8;position:sticky;top:0;cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}select,input{padding:8px;margin:5px;border:1px solid #aebdce;border-radius:4px;max-width:100%}.filters{display:flex;flex-wrap:wrap;gap:5px}caption{text-align:left;font-weight:600}.small{font-size:12px;color:#4a5c70}.bad{background:#ffe7e7}.good{background:#e0f4e8}button{padding:8px;margin:5px}td.caption{min-width:250px;white-space:pre-wrap}a{color:#174f80}
</style><main><h1>BrandBridge: frozen caption-classification experiments</h1>
<p>Development only · Four methods, five preservation slots · No new training, inference, selection or Test evaluation.</p>
<div class="notice">Reduced-taxonomy results are post-hoc sensitivity rescores of existing predictions. Changes reflect broader labels and a narrower evaluation population, not newly improved models.</div>
<p>No new winner is selected. Missing artifacts are unavailable, not zero. Partial exports are descriptive and excluded from authoritative rankings. No rankings are generated here.</p>
<label>Evaluation scenario <select id="scenario"></select></label>
<section><h2>Frozen candidate register and verification</h2><div id="register" class="scroll"></div><details><summary>Artifact presence, hashes, configuration, environment and historical metric reconciliation</summary><pre id="verification"></pre></details></section>
<section><h2>Dataset and scenario population</h2><pre id="dataset"></pre><div id="population"></div><div id="mapping" class="scroll"></div></section>
<section><h2>Overall comparison</h2><p class="small">Fixed targets from the selected versioned scenario; zero division = 0. Creator-average accuracy averages each creator's retained-post accuracy over creators with retained posts. Click table headers to sort.</p><div id="overall" class="scroll"></div></section>
<section><h2>Per-category comparison and F1 heatmap</h2><p class="small">Support below 30 is flagged. Scores from tiny categories can change sharply after one prediction.</p><div id="heatmap" class="scroll"></div><div id="categories" class="scroll"></div></section>
<section><h2>Record-provenance breakdown</h2><p>PUBLIC_OBSERVABLE is not evidence of human-reviewed labels. Fixed-label macro-F1 and true-supported-category macro-F1 have separate denominators; category lists and predictions outside those lists are disclosed.</p><div id="provenance" class="scroll"></div></section>
<section><h2>Side-by-side error inspector</h2><p id="participants"></p><div class="filters">
<label>True target <select id="truth"></select></label><label>Candidate <select id="candidate"></select></label>
<label>Prediction <select id="prediction"></select></label><label>Provenance <select id="origin"></select></label>
<label>Filter <select id="filter"><option value="all">All posts</option><option value="any_wrong">At least one wrong</option><option value="all_wrong">All participants wrong</option><option value="disagreement">Scenario prediction disagreement</option><option value="mixed">One correct, another wrong</option><option value="excluded">Any excluded-category prediction</option><option value="original_disagreement">Original-label disagreement (separate view)</option></select></label>
<label>Caption search <input id="search" placeholder="Hindi, English, emoji…"></label></div>
<p id="rowcount"></p><button id="previous">Previous 100</button><button id="next">Next 100</button><div id="errors" class="scroll"></div></section>
<section><h2>Confusion matrices</h2><p>Rows are true targets. Reduced matrices contain all scenario target columns plus an excluded-prediction column. Every retained row is counted. Row-normalised values divide by the full true-row support, including excluded predictions.</p><label>Candidate <select id="matrixCandidate"></select></label><label>Values <select id="matrixMode"><option value="counts">Counts</option><option value="row_normalised">Row-normalised</option></select></label><div id="matrix" class="scroll"></div><div id="excludedBreakdown"></div></section>
<section><h2>Scenario sensitivity summary</h2><p>Different populations and label widths: do not interpret cross-scenario changes as model improvement. Original preservation/selection roles remain unchanged.</p><div id="sensitivity" class="scroll"></div></section>
<section><h2>Practical requirements and timing scopes</h2><p>No new benchmark ran. Missing hardware/durations remain unavailable. Cached prediction is not end-to-end raw-caption inference; measurements with different sample sizes, precision, devices and loading boundaries are not directly comparable.</p><div id="runtime"></div></section>
<section><h2>Limitations and reproducibility</h2><ul><li>Synthetic-heavy Development; limited public-observable creator coverage.</li><li>Unknown human label-review provenance and remaining heuristic template overlap.</li><li>Rare-category instability, repeated Development selection and unequal tuning budgets.</li><li>Native probabilities/margins are uncalibrated; no independent Test evaluation.</li><li>Reduced taxonomy removes product coverage and broadens labels.</li><li>Artifact gaps are listed per candidate. In particular, Method04’s adapted encoder training bundle may remain externally referenced; saved-prediction comparisons do not load it.</li></ul><pre id="limits"></pre><p>Local, offline report. Captions and IDs are private; keep this report and aligned exports out of Git/public sharing.</p></section>
</main><script type="application/json" id="data">REPORT_DATA_PLACEHOLDER</script><script>
'use strict';
const D=JSON.parse(document.getElementById('data').textContent), $=id=>document.getElementById(id);
const esc=v=>String(v??'Unavailable').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const display=v=>v===null||v===undefined?'Unavailable':typeof v==='object'?JSON.stringify(v):typeof v==='number'&&!Number.isInteger(v)?v.toFixed(6):String(v);
function table(id,rows,cols){const el=$(id);if(!rows.length){el.textContent='Unavailable';return;}cols=cols||Object.keys(rows[0]);let order=rows.slice(),asc=true;function draw(){el.innerHTML='<table><thead><tr>'+cols.map(k=>'<th>'+esc(k)+'</th>').join('')+'</tr></thead><tbody>'+order.map(r=>'<tr>'+cols.map(k=>'<td>'+esc(display(r[k]))+'</td>').join('')+'</tr>').join('')+'</tbody></table>';el.querySelectorAll('th').forEach((th,i)=>th.onclick=()=>{let k=cols[i];order.sort((a,b)=>{let x=a[k],y=b[k];return (typeof x==='number'&&typeof y==='number'?x-y:String(x??'').localeCompare(String(y??'')))*(asc?1:-1)});asc=!asc;draw()});}draw();}
function options(id,values,all=false){$(id).innerHTML=(all?'<option value="">All</option>':'')+values.map(v=>'<option value="'+esc(v)+'">'+esc(v)+'</option>').join('');}
let S,page=0;
function refresh(){S=D.scenarios[$('scenario').value];const def=S.definition;
$('dataset').textContent=JSON.stringify(D.register.dataset,null,2);
$('population').textContent=JSON.stringify(S.population,null,2);
table('mapping',Object.entries(def.mapping).map(([original,target])=>({original,target:target===null?'Excluded by true label':target,display_name:def.display_names[target]??null})));
table('overall',S.overall,['candidate_id','verification','posts','macro_f1','accuracy','weighted_f1','creator_average_accuracy','correct','errors','excluded_predictions']);
table('categories',S.per_category,['candidate_id','category','support','precision','recall','f1','false_positives','false_negatives','low_support']);
let heat='<table><tr><th>Target</th>'+S.participants.map(esc).map(x=>'<th>'+x+'</th>').join('')+'</tr>';
for(const label of def.evaluation_labels){heat+='<tr><td>'+esc(def.display_names[label])+'</td>';for(const key of S.participants){const r=S.per_category.find(x=>x.candidate_id===key&&x.category===label);heat+='<td style="background:hsl(145,45%,'+(r?98-r.f1*35:100)+'%)">'+(r?(100*r.f1).toFixed(2)+'%'+(r.low_support?' ⚠':''):'Unavailable')+'</td>';}heat+='</tr>';} $('heatmap').innerHTML=heat+'</table>';
table('provenance',S.provenance,['candidate_id','provenance','posts','creators','accuracy','errors','macro_f1','fixed_label_count','true_supported_macro_f1','true_supported_categories','predictions_outside_true_supported_labels']);
options('truth',def.evaluation_labels,true);options('candidate',S.participants);options('prediction',[...def.evaluation_labels,'__excluded_prediction__'],true);options('origin',[...new Set(S.errors.map(r=>r.data_provenance||'UNKNOWN'))],true);options('matrixCandidate',S.participants);
$('participants').textContent='Participating saved prediction exports: '+S.participants.join(', ')+'. Scenario-mapped labels drive correctness/disagreement. The original-label disagreement filter is separate.';
page=0;drawErrors();drawMatrix();table('excludedBreakdown',S.excluded_predictions);
}
function filtered(){const key=$('candidate').value,truth=$('truth').value,pred=$('prediction').value,origin=$('origin').value,mode=$('filter').value,q=$('search').value.toLocaleLowerCase();return S.errors.filter(r=>{if(truth&&r.scenario_true_category!==truth)return false;if(pred&&r[key+'__scenario_prediction']!==pred)return false;if(origin&&(r.data_provenance||'UNKNOWN')!==origin)return false;if(q&&!r.original_caption.toLocaleLowerCase().includes(q))return false;const ok=S.participants.map(k=>r[k+'__correct']);const guesses=S.participants.map(k=>r[k+'__scenario_prediction']);if(mode==='any_wrong'&&ok.every(Boolean))return false;if(mode==='all_wrong'&&ok.some(Boolean))return false;if(mode==='disagreement'&&new Set(guesses).size<2)return false;if(mode==='mixed'&&(!ok.some(Boolean)||ok.every(Boolean)))return false;if(mode==='excluded'&&!S.participants.some(k=>r[k+'__excluded_prediction']))return false;if(mode==='original_disagreement'&&new Set(S.participants.map(k=>r[k+'__original_predicted_category'])).size<2)return false;return true;});}
function drawErrors(){let rows=filtered();page=Math.max(0,Math.min(page,Math.max(0,Math.ceil(rows.length/100)-1)));$('rowcount').textContent=rows.length+' matching posts; page '+(page+1)+' of '+Math.max(1,Math.ceil(rows.length/100));let cols=['post_id','creator_id','group_id','data_provenance','original_caption','original_true_category','scenario_true_category'];for(const k of S.participants)cols.push(k+'__original_predicted_category',k+'__scenario_prediction',k+'__correct',k+'__excluded_prediction');table('errors',rows.slice(page*100,page*100+100),cols);}
function drawMatrix(){let m=S.matrices[$('matrixCandidate').value];if(!m){$('matrix').textContent='Unavailable';return;}let values=m[$('matrixMode').value];table('matrix',m.true_labels.map((label,i)=>Object.fromEntries([['true_category',label],...m.prediction_columns.map((c,j)=>[c,values[i][j]])])),['true_category',...m.prediction_columns]);}
options('scenario',Object.keys(D.scenarios));
table('register',D.register.candidates.map(c=>({candidate:c.candidate_id,method:c.method_id,role:c.role,run_id:c.run_id,authoritative_designation:c.authoritative_designation,verification:D.validation.find(v=>v.candidate_id===c.candidate_id)?.verification,missing:c.missing_reasons})));
$('verification').textContent=JSON.stringify(D.validation,null,2);$('limits').textContent=D.limitations.join('\n');
let sensitivity=[];for(const [name,view] of Object.entries(D.scenarios))for(const r of view.overall)sensitivity.push({scenario:name,candidate:r.candidate_id,posts:r.posts,macro_f1:r.macro_f1,accuracy:r.accuracy,weighted_f1:r.weighted_f1,errors:r.errors});table('sensitivity',sensitivity);
table('runtime',D.validation.map(v=>({candidate:v.candidate_id,model_size_bytes:v.artifacts.model?.bytes??null,size_scope:v.artifacts.model?'Recorded classifier/pipeline only; encoder footprint is separate':null,encoder_bytes:v.artifacts.encoder_weights?.bytes??v.runtime?.encoder_weights_bytes??v.runtime?.encoder_bytes??null,total_inference_bytes:v.runtime?.total_inference_bytes??null,training_device:v.training_record?.training_identity?.device??null,training_seconds:v.training_record?.training_seconds??null,selected_checkpoint:v.training_record?.selected_checkpoint??null,selected_settings:v.selected_settings,environment:v.environment,runtime:v.runtime,configuration:v.configuration})));
$('scenario').onchange=refresh;for(const id of ['truth','candidate','prediction','origin','filter','search'])$(id).oninput=()=>{page=0;drawErrors()};$('previous').onclick=()=>{page--;drawErrors()};$('next').onclick=()=>{page++;drawErrors()};$('matrixCandidate').onchange=drawMatrix;$('matrixMode').onchange=drawMatrix;refresh();
</script></html>"""

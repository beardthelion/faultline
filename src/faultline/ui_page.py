"""The single page served by faultline ui. Plain HTML, CSS and JS, no external assets."""

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Faultline</title>
<style>
:root{--b:#dee2e6;--m:#868e96;--a:#1c7ed6;--g:#2f9e44;--r:#e03131;--y:#f08c00}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;color:#212529;background:#f8f9fa}
header{display:flex;gap:16px;align-items:baseline;padding:12px 20px;background:#212529;color:#f8f9fa}
header h1{font-size:18px;margin:0}header .s{color:#adb5bd;font-size:12px}
main{display:grid;grid-template-columns:minmax(380px,1fr) minmax(420px,1.25fr);gap:14px;padding:14px 20px}
.card{background:#fff;border:1px solid var(--b);border-radius:8px;padding:12px 14px}
.card h2{font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--m);margin:0 0 10px}
button{font:inherit;padding:6px 12px;border-radius:6px;border:1px solid var(--b);background:#fff;cursor:pointer}
button.p{background:var(--a);color:#fff;border-color:var(--a)}button:disabled{opacity:.45;cursor:default}
select,textarea{font:inherit;padding:5px;border:1px solid var(--b);border-radius:6px}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0}
#drop{border:2px dashed var(--b);border-radius:8px;padding:16px;text-align:center;color:var(--m);margin:8px 0}
#drop.over{border-color:var(--a);background:#e7f5ff}
.bar{height:10px;background:#f1f3f5;border-radius:5px;overflow:hidden;display:flex}
.bar span{display:block;height:100%}
.mod{display:grid;grid-template-columns:90px 1fr 120px;gap:8px;align-items:center;font-size:13px;margin:3px 0}
.num{font-variant-numeric:tabular-nums;text-align:right}
table{border-collapse:collapse;width:100%;font-size:12px}td,th{padding:2px 6px;border-bottom:1px solid #f1f3f5;text-align:left}
.files{max-height:260px;overflow:auto;margin-top:8px}
.x{border:none;background:none;color:var(--r);padding:0 4px}
.kv{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:8px}
.kv div{background:#f8f9fa;border-radius:6px;padding:6px 8px}.kv b{display:block;font-size:16px}.kv small{color:var(--m)}
.err{color:var(--r);white-space:pre-wrap}.muted{color:var(--m)}.ok{color:var(--g)}.warn{color:var(--y)}
.ask{display:grid;grid-template-columns:1.1fr 1fr;gap:18px;margin-top:10px}
.ask pre{white-space:pre-wrap;font-size:11.5px;background:#f8f9fa;padding:6px;border-radius:6px;margin:4px 0 10px;max-height:160px;overflow:auto}
.answer{white-space:pre-wrap}
a{color:var(--a)}
#full,#askcard{grid-column:1/-1}iframe{width:100%;height:1100px;border:1px solid var(--b);border-radius:8px;background:#fff}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--y);margin-right:6px;animation:p 1s infinite}
@keyframes p{50%{opacity:.3}}
</style></head><body>
<header><h1>Faultline</h1><span class="s" id="hdr"></span></header>
<main>
<section>
 <div class="card"><h2>Bundle</h2>
  <div class="row"><button class="p" id="demo">Load demo bundle</button>
   <select id="scale"><option value="">about 0.5M tokens</option><option value="1M">1M tokens</option><option value="2M">2M tokens</option><option value="3M">3M tokens</option></select>
   <button id="reset">Remove all and start over</button></div>
  <div id="drop">Drop log, config, doc or ticket files or folders here, or <label style="color:var(--a);cursor:pointer"><input type="file" id="pick" multiple hidden>choose files</label>
   <div class="row" style="justify-content:center">Treat loose files as <select id="modality"><option value="auto">guess from name</option><option value="logs">telemetry (logs)</option><option value="config">config</option><option value="docs">reference docs</option><option value="tickets">tickets</option></select></div>
   <div class="muted" style="font-size:12px">Files are written to the run directory on this machine and packed locally. Ground truth files are refused.</div></div>
  <div id="upmsg"></div>
  <div id="ledger"></div>
 </div>
</section>
<section>
 <div class="card"><h2>Audit</h2>
  <div class="row"><button class="p" id="audit">Audit the whole bundle with Savant</button><button id="rag">Savant on top-8 retrieved chunks</button></div>
  <div class="muted" id="cost"></div>
  <div id="job"></div>
 </div>
 <div class="card" style="margin-top:14px"><h2>Score against ground truth</h2><div id="score"></div></div>
</section>
 <section id="askcard" class="card"><h2>Ask the bundle</h2>
  <textarea id="q" rows="3" style="width:100%" placeholder="e.g. Why did node-07 reset on the second night, and what changed before it?"></textarea>
  <div class="row"><button class="p" id="askb">Ask Savant (whole bundle)</button><span class="muted" id="askcost"></span></div>
  <div id="asks"></div>
 </section>
<section id="full" class="card"><h2>Results: timeline, fault graph, citations (click a line to open the corpus)</h2><iframe id="report" src="/report"></iframe></section>
</main>
<script>
var S=null, lastJob=null, busy=false;
var COLORS={reference:"#74c0fc",config:"#b197fc",tickets:"#ffa94d",telemetry:"#69db7c",other:"#ced4da"};
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c];});}
function fmt(n){return n==null?"-":Number(n).toLocaleString();}
function money(x){return x==null?"-":"$"+Number(x).toFixed(4);}
function $(id){return document.getElementById(id);}
function post(url,body){return fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body||{})}).then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||r.status);return j;});});}
function corpusLink(p,l){return "/corpus?path="+encodeURIComponent(p)+"&line="+l+"#L"+l;}
function refresh(){return fetch("/api/state").then(function(r){return r.json();}).then(function(s){S=s;render();});}
function render(){
 var s=S; busy=!!(s.job&&s.job.state==="running");
 $("hdr").textContent="run dir "+s.run+"  |  API key "+(s.key_present?"present (never sent to this page)":"missing: export SUBQ_API_KEY before starting")+"  |  127.0.0.1 only";
 var mods=Object.keys(s.by_modality), total=s.total_tokens, h="";
 if(!s.files.length){h='<p class="muted">Empty bundle. Load the demo or drop files.</p>';}
 else{
  var pct=Math.min(100,100*total/s.budget);
  h+='<div class="row"><b>'+fmt(total)+'</b> o200k tokens of '+fmt(s.budget)+' budget ('+pct.toFixed(1)+'%), '+s.files.length+' files'+(s.truth?', <span class="ok">ground truth held outside the bundle</span>':'')+'</div>';
  h+='<div class="bar">'; mods.forEach(function(m){h+='<span title="'+m+'" style="width:'+(100*s.by_modality[m].tokens/s.budget)+'%;background:'+COLORS[m]+'"></span>';}); h+='</div>';
  mods.forEach(function(m){var v=s.by_modality[m];h+='<div class="mod"><span><span style="color:'+COLORS[m]+'">&#9632;</span> '+m+'</span><div class="bar"><span style="width:'+(100*v.tokens/Math.max(1,total))+'%;background:'+COLORS[m]+'"></span></div><span class="num">'+fmt(v.tokens)+' / '+v.files+' files</span></div>';});
  h+='<div class="files"><table><tr><th>file</th><th>modality</th><th class="num">lines</th><th class="num">tokens</th><th></th></tr>';
  s.files.forEach(function(f){h+='<tr><td><a target="_blank" href="'+corpusLink(f.path,1)+'">'+esc(f.path)+'</a></td><td>'+esc(f.modality)+'</td><td class="num">'+fmt(f.lines)+'</td><td class="num">'+fmt(f.tokens)+'</td><td><button class="x" title="remove" data-rm="'+esc(f.path)+'">&#10005;</button></td></tr>';});
  h+='</table></div>';
 }
 if(s.pack_error)h+='<p class="err">'+esc(s.pack_error)+'</p>';
 $("ledger").innerHTML=h;
 document.querySelectorAll("[data-rm]").forEach(function(b){b.onclick=function(){if(busy)return;post("/api/remove",{path:b.getAttribute("data-rm")}).then(refresh).catch(showUpErr);};});
 var full=s.audits.full, est=total/1e6*0.10, c="";
 if(total){c="Full audit sends "+fmt(total)+" tokens: about $"+est.toFixed(2)+" uncached input plus output";
  if(full&&!full.stale)c+=". This exact bundle has been sent before; if that was recent, the prefix can come from cache (about $"+(total/1e6*0.01).toFixed(2)+" input).";
  c+=" Typical wait: 5 to 15 minutes before the first token at 3M.";}
 $("cost").textContent=c;
 $("askcost").textContent=total?"sends the whole bundle, about $"+(total/1e6*0.01).toFixed(2)+" to $"+est.toFixed(2)+" depending on cache":"";
 ["demo","reset","audit","askb"].forEach(function(id){$(id).disabled=busy||((id==="audit"||id==="askb")&&(!total||!s.key_present||!!s.pack_error));});
 $("rag").disabled=busy||!s.truth||!s.key_present; $("rag").title=s.truth?"":"needs the demo ground truth for its operator questions";
 renderJob(s.job); renderScore(s); renderAsks(s.asks);
 if(s.job&&s.job.state!=="running"&&lastJob!==s.job.id+s.job.state){ if(lastJob!==null) reloadReport(); lastJob=s.job.id+s.job.state;}
 else if(s.job&&s.job.state==="running") lastJob=s.job.id+"running";
}
function reloadReport(){$("report").src="/report?t="+Date.now();}
function cell(label,v){return '<div><small>'+label+'</small><b>'+v+'</b></div>';}
function renderJob(j){
 if(!j){$("job").innerHTML="";return;}
 var p=j.progress||{}, h='<div class="row">'+(j.state==="running"?'<span class="dot"></span>':'')+'<b>'+esc(j.label)+'</b> <span class="muted">'+esc(j.state==="running"?(p.phase==="waiting"?"waiting for the first token (the model reasons before it answers)":(p.phase||"")):j.state)+'</span></div>';
 var cached=p.cached_tokens, prompt=p.prompt_tokens;
 h+='<div class="kv">'+cell("elapsed",j.elapsed_s+" s")+cell("first token",p.ttft_s!=null?p.ttft_s+" s":"waiting")
  +cell("prompt tokens",fmt(prompt!=null?prompt:p.prompt_tokens_o200k))+cell("cache hits",cached!=null?fmt(cached)+(prompt?" ("+(100*cached/prompt).toFixed(1)+"%)":""):"-")
  +cell("output",p.completion_tokens!=null?fmt(p.completion_tokens)+" tok":fmt(p.output_chars)+" chars")+cell("stream events",fmt(p.stream_events)+(p.reasoning_chars?" / "+fmt(p.reasoning_chars)+" reasoning chars":""))+cell("cost",money(p.cost_usd))+cell("attempt",p.attempt||1)+'</div>';
 if(j.error)h+='<p class="err">'+esc(j.error)+'</p>';
 $("job").innerHTML=h;
}
function renderScore(s){
 var h="";
 if(!s.truth){$("score").innerHTML='<p class="muted">No ground truth for this bundle. Scoring appears for generated demo bundles; your own bundles are judged by reading the cited lines.</p>';return;}
 [["savant_full","Savant, whole bundle"],["savant_rag","Savant, top-8 TF-IDF chunks"],["savant_rag_embed","Savant, embedding chunks (same token budget)"]].forEach(function(k){var v=s.score[k[0]];var a=s.audits[k[0]==="savant_full"?"full":"rag"];
  if(!v&&k[0]==="savant_rag_embed")return;
  if(!v){h+='<p class="muted">'+k[1]+': not run yet'+(a&&a.stale?' (an older audit is stale: the bundle changed)':'')+'</p>';return;}
  h+='<div class="row"><b>'+k[1]+'</b>'+(a&&a.stale?' <span class="warn">stale: bundle changed since this audit</span>':'')+'</div><div class="kv">'+cell("faults found",v.faults_found+" / 5"+(v.faults_partial?" (+"+v.faults_partial+" partial)":""))
   +cell("findings",v.findings)+cell("red herrings flagged",v.red_herring_false_positives+" / 6")+cell("citations resolve",v.citations_valid+" / "+v.citations_total)+'</div>';});
 [[s.baseline,"Keyword (TF-IDF) retrieval baseline"],[s.baseline_embed,"Embedding retrieval baseline ("+esc(s.embed_model)+")"]].forEach(function(bb){var rows=bb[0]||[];if(!rows.length)return;
  h+='<div class="row" style="margin-top:10px"><b>'+bb[1]+'</b> <span class="muted">one query per fault</span></div><table><tr><th>top-k</th><th>faults with all evidence retrieved</th><th>evidence lines</th><th>originating change retrieved</th></tr>';
  rows.forEach(function(b){h+='<tr><td>'+b.k+'</td><td>'+b.fully_evidenced+' / 5</td><td>'+b.evidence_found+' / '+b.evidence_total+'</td><td>'+b.cause_found+' / 5</td></tr>';});h+='</table>';});
 $("score").innerHTML=h;
}
function renderAsks(asks){
 var h="";
 asks.forEach(function(a){
  h+='<div class="ask"><div><b>Savant</b> <span class="muted">'+esc(a.confidence||"")+', '+money(a.telemetry&&a.telemetry.cost_usd)+', first token '+esc(a.telemetry&&a.telemetry.ttft_s)+' s</span><p><i>'+esc(a.question)+'</i></p><div class="answer">'+esc(a.answer)+'</div><ol>';
  (a.citations||[]).forEach(function(c){h+='<li><a target="_blank" href="'+corpusLink(c.file_path,c.line_start)+'">'+esc(c.file_path)+':'+c.line_start+(c.line_end>c.line_start?'-'+c.line_end:'')+(c.manual_clause?' ('+esc(c.manual_clause)+')':'')+'</a> '+(c.valid?'<span class="ok">resolves</span>':'<span class="err">does not resolve</span>')+'<br><span class="muted">'+esc(c.quote||"")+'</span></li>';});
  h+='</ol>'+(a.parse_notes&&a.parse_notes.length?'<p class="warn">'+esc(a.parse_notes.join("; "))+'</p>':'')+'</div><div><b>Keyword baseline</b> <span class="muted">top 5 TF-IDF chunks for the same question</span>';
  (a.keyword_baseline||[]).forEach(function(k){h+='<div><a target="_blank" href="'+corpusLink(k.path,k.start)+'">'+esc(k.path)+':'+k.start+'-'+k.end+'</a><pre>'+esc(k.text)+'</pre></div>';});
  h+='</div></div><hr>';});
 $("asks").innerHTML=h;
}
function showUpErr(e){$("upmsg").innerHTML='<p class="err">'+esc(e.message||e)+'</p>';}
function readFiles(list){return Promise.all(list.map(function(f){return f.file.text().then(function(t){return {name:f.name,text:t};});}));}
function upload(list){
 if(!list.length||busy)return;
 $("upmsg").innerHTML='<p class="muted">reading '+list.length+' files...</p>';
 readFiles(list).then(function(files){
  var batches=[],cur=[],size=0;files.forEach(function(f){if(size+f.text.length>40e6&&cur.length){batches.push(cur);cur=[];size=0;}cur.push(f);size+=f.text.length;});if(cur.length)batches.push(cur);
  var done=[],chain=Promise.resolve();
  batches.forEach(function(b){chain=chain.then(function(){return post("/api/upload",{files:b,modality:$("modality").value}).then(function(r){done=done.concat(r.written);if(r.pack_error)throw new Error(r.pack_error);});});});
  return chain.then(function(){$("upmsg").innerHTML='<p class="ok">added '+done.length+' files and repacked</p>';});
 }).catch(showUpErr).then(refresh);
}
function walk(entry,prefix,out){
 return new Promise(function(res){
  if(entry.isFile){entry.file(function(f){out.push({name:prefix+f.name,file:f});res();},function(){res();});}
  else if(entry.isDirectory){var r=entry.createReader(),all=[];(function next(){r.readEntries(function(es){if(!es.length){Promise.all(all.map(function(e){return walk(e,prefix+entry.name+"/",out);})).then(res);}else{all=all.concat(Array.prototype.slice.call(es));next();}},function(){res();});})();}
  else res();});
}
var drop=$("drop");
drop.addEventListener("dragover",function(e){e.preventDefault();drop.classList.add("over");});
drop.addEventListener("dragleave",function(){drop.classList.remove("over");});
drop.addEventListener("drop",function(e){e.preventDefault();drop.classList.remove("over");var out=[],items=e.dataTransfer.items,ps=[];
 for(var i=0;i<items.length;i++){var en=items[i].webkitGetAsEntry&&items[i].webkitGetAsEntry();if(en)ps.push(walk(en,"",out));}
 Promise.all(ps).then(function(){upload(out);});});
$("pick").onchange=function(){var out=[];Array.prototype.forEach.call(this.files,function(f){out.push({name:f.name,file:f});});upload(out);this.value="";};
$("demo").onclick=function(){post("/api/demo",{scale:$("scale").value}).then(refresh).catch(showUpErr);};
$("reset").onclick=function(){if(confirm("Remove every file and result in this run directory?"))post("/api/reset").then(function(){reloadReport();return refresh();}).catch(showUpErr);};
$("audit").onclick=function(){post("/api/audit",{rag:false}).then(refresh).catch(function(e){alert(e.message);});};
$("rag").onclick=function(){post("/api/audit",{rag:true}).then(refresh).catch(function(e){alert(e.message);});};
$("askb").onclick=function(){post("/api/ask",{question:$("q").value}).then(refresh).catch(function(e){alert(e.message);});};
function loop(){refresh().catch(function(){}).then(function(){setTimeout(loop,busy?1500:8000);});}
loop();
</script></body></html>
"""

'use strict';
const $=id=>document.getElementById(id);
const el=(tag,txt,cls)=>{const node=document.createElement(tag);if(txt!==undefined&&txt!==null)node.textContent=String(txt);if(cls)node.className=cls;return node;};
const replace=(id,...nodes)=>$(id).replaceChildren(...nodes);
const statusLabels={matched:'Matched',underpaid:'Underpaid',overpaid:'Overpaid',missing:'Missing payment',orphan:'Extra deposit',duplicate:'Duplicate ID',open:'Open',resolved:'Resolved',clear:'Clear',low:'Low',medium:'Medium',high:'High',critical:'Critical'};
const statusColor={matched:'positive',underpaid:'warning',overpaid:'info',missing:'danger',orphan:'purple',duplicate:'warning',open:'warning',resolved:'positive',clear:'neutral',low:'positive',medium:'warning',high:'danger',critical:'danger'};
const chartColors={matched:'#15977c',underpaid:'#de9446',overpaid:'#5e89c2',missing:'#d66565',orphan:'#8d79bd'};
let user=null,batch=null,history=[],users=[],view='overview',active=null,activeBatch=null,epoch=0;
const filters={reconciliation:{q:'',review:'',outcome:'',severity:'',sort:'reference',page:0},cases:{q:'',review:'',outcome:'',severity:'',sort:'risk',page:0}};
const viewNames={overview:'Overview',import:'Import transactions',reconciliation:'Reconciliation',cases:'Case management',risk:'Risk intelligence',matching:'Smart matching',assistant:'Financial assistant',reports:'Reports & exports',audit:'Audit history',settings:'Settings'};
const isReviewer=()=>['admin','reviewer'].includes(user?.role);
const isAnalyst=()=>['admin','analyst'].includes(user?.role);
const tag=(name)=>el('span',statusLabels[name]||name,'tag '+(statusColor[name]||'neutral'));
const money=(num,currency=batch?.currency||'INR')=>{
  if(num===null||num===undefined)return 'Unavailable';
  const val=BigInt(num),abs=val<0n?-val:val,grouped=(abs/100n).toLocaleString(currency==='INR'?'en-IN':'en-US');
  return (val<0n?'−':'')+({INR:'₹',USD:'$',GBP:'£',EUR:'€'}[currency]||currency+' ')+grouped+'.'+(abs%100n).toString().padStart(2,'0');
};
const deltaMoney=n=>(BigInt(n)>0n?'+':'')+money(n);
const pct=n=>n===null||n===undefined?'N/A':n+'%';
const empty=(t='Select or import a batch to get started.')=>el('div',t,'empty');
const dateText=s=>s?s.slice(0,19).replace('T',' ')+' UTC':'';
const cap=s=>s.charAt(0).toUpperCase()+s.slice(1);
function button(txt,fn,cls='secondary'){const b=el('button',txt,cls);b.type='button';b.onclick=fn;return b;}
function notice(txt,err=false){$('message').hidden=!txt;$('message').textContent=txt||'';$('message').className='notice'+(err?' error':'');}
function setBusy(b,busy){if(b){b.disabled=busy;b.setAttribute('aria-busy',String(busy));}}
async function api(path,body){
  const response=await fetch('/api/'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const result=await response.json();
  if(!response.ok){if(response.status===401 && path!=='login'){showLogin();}throw Error(result.error||'Request failed');}
  return result;
}
async function run(fn,b){
  setBusy(b,true);notice('');
  try{await fn();}catch(e){notice(e.message,true);}finally{setBusy(b,false);}
}
function showLogin(){
  user=null;batch=null;epoch++;$('workspace').hidden=true;$('loginPage').hidden=false;
  if($('caseDialog').open)$('caseDialog').close();
  $('loginPassword').value='';$('loginError').hidden=true;$('loginUser').focus();
}
async function showWorkspace(newUser){
  user=newUser;$('loginPage').hidden=true;$('workspace').hidden=false;
  $('profileName').textContent=user.username;$('avatar').textContent=user.username[0].toUpperCase();$('profileRole').textContent=cap(user.role);$('accountInfo').textContent='Signed in as '+user.username+' · '+cap(user.role);
  $('userAdmin').hidden=user.role!=='admin';
  document.querySelectorAll('.sample').forEach(b=>b.disabled=!isAnalyst());
  $('uploadForm').querySelectorAll('input,button').forEach(b=>b.disabled=!isAnalyst());
  $('matchingForm').querySelectorAll('input,button').forEach(b=>b.disabled=!isAnalyst());
  showView('overview');await refresh();
}
function showView(name){
  view=name;document.querySelectorAll('.view').forEach(s=>s.hidden=s.id!=='view-'+name);
  document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b.dataset.view===name);if(b.dataset.view===name)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
  $('crumb').textContent=viewNames[name];$('sidebar').classList.remove('show');
  if(name==='overview'&&batch)renderOverview();
  if(name==='reconciliation'||name==='cases')renderTable(name);
  if(name==='risk')renderRisk();
  if(name==='settings')renderUsers();
  notice('');window.scrollTo(0,0);
}
async function refresh(id){
  const turn=++epoch;
  let [batches,h,u]=await Promise.all([api('batches'),api('history'),api('users')]);
  if(turn!==epoch)return;
  history=h;users=u;
  const selected=id||batch?.id||batches[0]?.id;
  $('batchSelect').replaceChildren(...(batches.length?batches.map(b=>new Option(b.currency+' · '+b.order_count+' orders · '+b.created.slice(0,10)+' · '+b.id.slice(0,6),b.id)):[new Option('No batches','')]));
  if(selected){$('batchSelect').value=selected;const detail=await api('batches/'+selected);if(turn!==epoch)return;const changed=batch?.id!==detail.id;batch=detail;
    if(changed){Object.values(filters).forEach(f=>f.page=0);$('matches').textContent='Click Find suggestions to analyze this batch.';$('mlResult').textContent='No model run yet. Rule scores are always available.';replace('chat',el('div','Ready to answer questions about this batch.','bubble bot'));}
  }else batch=null;
  renderAll();
}
async function ingest(sample,buttonElement){
  return run(async()=>{let r=await api('sample',{sample});await refresh(r.id);showView('overview');notice(r.created?'Sample batch imported successfully.':'Existing batch opened — its review history is preserved.');},buttonElement);
}
function metric(label,value,sub,cls='',featured=false){
  const d=el('div',null,'metric'+(featured?' featured':''));const l=el('div',label,'metric-label');d.append(l,el('strong',value,'value '+cls),el('div',sub,'detail'));return d;
}
function barRow(label,value,ratio,color){
  const d=el('div',null,'bar-row'),l=el('div',null,'bar-label'),track=el('div',null,'bar-track'),fill=el('div',null,'bar-fill');
  l.append(el('span',label),el('b',value));fill.style.width=Math.max(0,Math.min(100,ratio*100))+'%';if(color)fill.style.backgroundColor=color;track.append(fill);d.append(l,track);return d;
}
function renderOverview(){
  if(!batch)return;
  const b=batch,m=b.metrics;
  const summary=el('span','Batch '+b.id.slice(0,10)+' · '+dateText(b.created)+' · '+b.currency);
  replace('batchSummary',el('span','● Reconciled','tag positive'),summary);
  replace('metrics',
    metric('Total expected',money(b.expected),b.order_count+' orders','',true),
    metric('Received (deduplicated)',money(b.received),(b.unique_settlements??'Unknown')+' unique settlements','',true),
    metric('Net difference',deltaMoney(m.net_difference),'Received − expected',BigInt(m.net_difference)===0n?'positive-text':'negative-text'),
    metric('Gross discrepancy',money(b.gross_difference),'Sum of absolute differences',BigInt(b.gross_difference)>0n?'warning-text':'positive-text'),
    metric('Raw bank deposits',money(b.raw_received),b.settlement_count+' bank rows'),
    metric('Duplicate excess',money(m.duplicate_amount),m.duplicate_rows===null?'Reimport original source to recover':m.duplicate_rows+' repeated rows excluded'),
    metric('Matched-order rate',pct(m.reconciliation_rate),m.counts.matched+' exact matches · '+m.split_orders+' split orders','positive-text'),
    metric('Open review cases',m.open_cases,m.resolved_cases+' resolved · '+m.duplicate_cases+' duplicate flags',m.open_cases?'warning-text':'positive-text'));
  const categories=['missing','underpaid','overpaid','orphan'],max=Math.max(1,...categories.map(k=>Number(m.amounts[k])));
  replace('breakdown',...categories.map(k=>barRow(statusLabels[k]+' · '+m.counts[k],money(m.amounts[k]),Number(m.amounts[k])/max,chartColors[k])));
  const total=b.items.length;
  replace('distribution',...Object.entries(m.counts).map(([k,v])=>{let d=el('div',null,'legend-item'),dot=el('span',null,'dot');dot.style.backgroundColor=chartColors[k];d.append(dot,el('span',statusLabels[k]),el('b',v));return d;}));
  drawDonut(m.counts,total);
  const rate=m.resolution_rate;
  replace('resolutionProgress',barRow('Case resolution progress',rate===null?'No review cases':m.resolved_cases+' / '+m.total_cases+' · '+pct(rate),(rate||0)/100));
  const sorted=b.items.filter(i=>i.review==='open').sort((a,b)=>b.risk_score-a.risk_score).slice(0,5);
  replace('priorityCases',...(sorted.length?sorted.map(i=>{const row=el('div',null,'case-list-row'),label=el('div',null,'case-label');label.append(el('b',i.reference),el('small',statusLabels[i.outcome]+(i.duplicate?' · Duplicate':'')));row.append(label,el('b',deltaMoney(i.delta)),tag(i.severity),button('View',()=>openCase(i),'compact secondary'));return row;}):[empty('All exceptions have been reviewed.')]));
  const historic=history.filter(h=>h.currency===b.currency).slice(0,6).reverse(),maxHist=Math.max(1,...historic.map(h=>Number(h.gross_difference)));
  $('historyCurrency').textContent=b.currency;
  replace('historyChart',...historic.map(h=>barRow(h.created.slice(0,10)+' · '+h.id.slice(0,6),money(h.gross_difference,h.currency),Number(h.gross_difference)/maxHist,h.id===b.id?'#168d79':'#8197aa')));
}
function drawDonut(counts,total){
  const c=$('donut'),ctx=c.getContext('2d');ctx.clearRect(0,0,200,200);let start=-Math.PI/2;
  ctx.lineWidth=24;
  for(const [k,v] of Object.entries(counts)){if(!v)continue;const end=start+v/total*Math.PI*2;ctx.beginPath();ctx.strokeStyle=chartColors[k];ctx.arc(100,100,77,start,end);ctx.stroke();start=end;}
  ctx.fillStyle=getComputedStyle(document.documentElement).getPropertyValue('--text');ctx.font='bold 33px Segoe UI, sans-serif';ctx.textAlign='center';ctx.fillText(total,100,100);ctx.fillStyle=getComputedStyle(document.documentElement).getPropertyValue('--muted');ctx.font='12px Segoe UI, sans-serif';ctx.fillText('REFERENCES',100,119);
}
function table(headers,rows){
  const wrap=el('div',null,'table-wrap'),t=el('table'),head=el('thead'),tr=el('tr'),body=el('tbody');
  headers.forEach(h=>tr.append(el('th',h)));head.append(tr);
  for(const row of rows){const r=el('tr');for(const val of row){let td=el('td');if(val&&typeof val==='object'&&val.nodeType){td.append(val);if(val.classList.contains('long'))td.className='wrap';}else td.textContent=val??'—';r.append(td);}body.append(r);}
  if(!rows.length){let tr=el('tr'),td=el('td','No records match the current selection.','empty');td.colSpan=headers.length;tr.append(td);body.append(tr);}
  t.append(head,body);wrap.append(t);return wrap;
}
function select(opts,value,label,cb){const s=el('select');s.setAttribute('aria-label',label);s.replaceChildren(...opts.map(([k,v])=>new Option(v,k)));s.value=value;s.onchange=()=>cb(s.value);return s;}
function filtered(kind){
  if(!batch)return [];
  const f=filters[kind];let rows=batch.items.filter(i=>(kind!=='cases'||i.review!=='clear')&&(!f.q||[i.reference,...i.ids,i.assignee].some(x=>x.toLowerCase().includes(f.q.toLowerCase())))&&(!f.review||i.review===f.review)&&(!f.outcome||(f.outcome==='duplicate'?i.duplicate:i.outcome===f.outcome))&&(!f.severity||i.severity===f.severity));
  if(f.sort==='risk')rows.sort((a,b)=>b.risk_score-a.risk_score||a.reference.localeCompare(b.reference));
  if(f.sort==='delta')rows.sort((a,b)=>Number(BigInt(b.delta)<0n?-BigInt(b.delta):BigInt(b.delta))-Number(BigInt(a.delta)<0n?-BigInt(a.delta):BigInt(a.delta)));
  if(f.sort==='priority'){let rank={critical:4,high:3,medium:2,low:1};rows.sort((a,b)=>rank[b.effective_priority]-rank[a.effective_priority]||b.risk_score-a.risk_score);}
  return rows;
}
function renderTable(kind,keepFocus=false){
  const cont=$(kind==='cases'?'caseContainer':'reconContainer'),f=filters[kind];
  if(!batch){cont.replaceChildren(empty());return;}
  if(kind==='cases'){
    const m=batch.metrics;replace('caseStats',metric('Total exceptions',m.total_cases,'All case records'),metric('Open',m.open_cases,'Awaiting review','warning-text'),metric('Resolved',m.resolved_cases,'Decisions recorded','positive-text'),metric('Assigned',batch.items.filter(i=>i.assignee).length,'Case ownership'));
  }
  const toolbar=el('div',null,'table-toolbar'),search=el('input');search.type='search';search.placeholder='Search reference or settlement ID';search.setAttribute('aria-label','Search references');search.value=f.q;
  const change=(key,val)=>{f[key]=val;f.page=0;drawRows();};
  search.oninput=()=>change('q',search.value);
  toolbar.append(search,select([['','All review statuses'],['open','Open'],['resolved','Resolved'],...(kind==='cases'?[]:[['clear','Clear']])],f.review,'Review status',v=>change('review',v)),select([['','All findings'],...['matched','missing','underpaid','overpaid','orphan','duplicate'].map(k=>[k,statusLabels[k]])],f.outcome,'Finding',v=>change('outcome',v)),select([['','All risk levels'],...['low','medium','high','critical'].map(k=>[k,cap(k)])],f.severity,'Risk level',v=>change('severity',v)),select([['reference','Sort: Reference'],['risk','Sort: Risk score'],['delta','Sort: Absolute delta'],['priority','Sort: Case priority']],f.sort,'Sort',v=>change('sort',v)));
  const body=el('div'),foot=el('div',null,'table-footer');
  function drawRows(){
    let rows=filtered(kind),n=rows.length,pages=Math.max(1,Math.ceil(n/25));f.page=Math.min(f.page,pages-1);
    const shown=rows.slice(f.page*25,f.page*25+25);
    if(kind==='cases'){
      body.replaceChildren(table(['Reference','Finding','Difference','Risk','Priority','Assignee','Review','Action'],shown.map(i=>[i.reference,finding(i),el('b',deltaMoney(i.delta),BigInt(i.delta)<0n?'negative-text':BigInt(i.delta)>0n?'warning-text':''),i.risk_score+'/100',tag(i.effective_priority),i.assignee||'Unassigned',tag(i.review),button('Open case',()=>openCase(i),'secondary compact')])));
    }else{
      body.replaceChildren(table(['Reference','Expected','Received','Difference','Finding','Risk','Review','Evidence'],shown.map(i=>[i.reference,money(i.expected),money(i.received),el('b',deltaMoney(i.delta),BigInt(i.delta)<0n?'negative-text':BigInt(i.delta)>0n?'warning-text':'positive-text'),finding(i),i.risk_score+'/100',tag(i.review),button('View',()=>openCase(i),'secondary compact')])));
    }
    let prev=button('← Previous',()=>{f.page--;drawRows();},'secondary compact'),next=button('Next →',()=>{f.page++;drawRows();},'secondary compact');prev.disabled=f.page===0;next.disabled=f.page>=pages-1;
    const p=el('div',null,'pagination');p.append(prev,next);foot.replaceChildren(el('span',n?(f.page*25+1)+'–'+Math.min(n,(f.page+1)*25)+' of '+n+' references · Page '+(f.page+1)+'/'+pages:'0 references'),p);
  }
  cont.replaceChildren(toolbar,body,foot);drawRows();
}
function finding(i){const d=el('div');d.append(tag(i.outcome));if(i.duplicate)d.append(document.createTextNode(' '),tag('duplicate'));if(i.split)d.append(document.createTextNode(' '),el('span','Split','tag info'));if(i.within_tolerance)d.append(document.createTextNode(' '),el('span','Within tolerance','tag neutral'));return d;}
function renderRisk(){
  if(!batch){replace('riskStats');replace('riskTable',empty());return;}
  const rows=batch.items.filter(i=>i.review!=='clear').sort((a,b)=>(a.review==='open'?0:1)-(b.review==='open'?0:1)||b.risk_score-a.risk_score);
  replace('riskStats',...['critical','high','medium','low'].map(k=>metric(cap(k)+' risk',rows.filter(i=>i.severity===k).length,'Flagged review references',k==='critical'||k==='high'?'negative-text':k==='medium'?'warning-text':'positive-text')));
  replace('riskTable',table(['Reference','Finding','Score','Severity','Reasons','Review','Action'],rows.slice(0,100).map(i=>[i.reference,finding(i),i.risk_score+'/100',tag(i.severity),el('span',i.risk_reasons.join(' · '),'long'),tag(i.review),button('Inspect',()=>openCase(i),'secondary compact')])),el('p','Showing up to 100 risk-ranked review references. Use Reconciliation to filter the entire ledger.','explain'));
}
function auditNodes(events){return events.length?events.map(a=>{const d=el('div',null,'audit-event'),body=el('div');body.append(el('b',cap(a.action)+(a.reference?' · '+a.reference:'')),el('small',dateText(a.at)+(a.reviewer?' · '+a.reviewer:'')));if(a.note)body.append(el('p',a.note));d.append(el('div','•','audit-dot'),body);return d;}):[empty('No recorded activity for this case.')];}
function renderUsers(){
  if(user?.role==='admin')replace('userList',table(['Username','Role'],users.map(u=>[u.username,cap(u.role)])));
}
function renderAll(){
  $('welcome').hidden=!!batch;$('overviewData').hidden=!batch;$('caseNav').textContent=batch?.metrics.open_cases??0;
  ['exportFiltered','exportCases','findMatches','runML'].forEach(id=>$(id).disabled=!batch);
  $('askForm').querySelectorAll('input,button').forEach(x=>x.disabled=!batch);
  $('matchingForm').querySelectorAll('input,button').forEach(x=>x.disabled=!batch||!isAnalyst());
  const down={pdfLink:'report',csvLink:'export',auditLink:'audit',auditDownload:'audit'};
  for(const [id,path] of Object.entries(down)){const a=$(id);if(batch){a.href='/api/batches/'+batch.id+'/'+path;a.removeAttribute('aria-disabled');}else{a.removeAttribute('href');a.setAttribute('aria-disabled','true');}}
  if(batch){$('tolerance').value=(Number(batch.tolerance)/100).toFixed(2);$('dateWindow').value=batch.date_window;replace('auditList',...auditNodes(batch.audit));}
  else {replace('auditList',empty());replace('caseStats');}
  replace('historyTable',table(['Batch','Created','Currency','Orders','Gross discrepancy','Open cases','Open'],history.map(h=>[h.id.slice(0,10),dateText(h.created),h.currency,h.order_count,money(h.gross_difference,h.currency),h.open_cases,button('Select',()=>run(async()=>{await refresh(h.id);showView('overview');}),'secondary compact')])));
  if(view==='overview')renderOverview();
  if(view==='cases'||view==='reconciliation')renderTable(view);
  if(view==='risk')renderRisk();
  renderUsers();
}
function openCase(i){
  if(!batch)return;
  active=i;activeBatch=batch.id;$('caseTitle').textContent=i.reference;$('caseMessage').hidden=true;
  const values=el('div',null,'dialog-values');
  for(const [label,n] of [['Expected',i.expected],['Received',i.received],['Difference',i.delta]]){const box=el('div',label);box.append(el('b',label==='Difference'?deltaMoney(n):money(n)));values.append(box);}
  const evidence=el('div',null,'case-explain');evidence.append(finding(i),document.createTextNode(' · '+cap(i.review)),el('p','Bank settlement IDs: '+(i.ids.join(', ')||'none')),el('p','Reference-level evidence; financial amounts are immutable in review.'));
  replace('caseEvidence',values,evidence);
  const risk=el('div',null,'case-explain');risk.append(el('b','Risk '+i.risk_score+'/100 · '+cap(i.severity)),el('p',i.risk_reasons.join(' · ')));replace('caseRisk',risk);
  $('assignee').replaceChildren(new Option('Unassigned',''),...users.filter(u=>['admin','reviewer'].includes(u.role)).map(u=>new Option(u.username,u.username)));$('assignee').value=i.assignee||'';$('priority').value=i.priority;$('caseNote').value='';$('reason').selectedIndex=0;
  const editable=i.review!=='clear'&&isReviewer();$('caseForm').hidden=!editable;$('caseReadOnly').hidden=editable;
  $('saveReview').textContent=i.review==='open'?'Resolve case':'Reopen case';
  replace('caseAudit',...auditNodes(batch.audit.filter(a=>a.reference===i.reference)));
  $('caseDialog').showModal();
}
async function submitCase(e){
  e.preventDefault();const submit=e.submitter;
  if(!active||!isReviewer())return;
  setBusy(submit,true);$('caseMessage').hidden=true;
  try{
    const payload={batch:activeBatch,reference:active.reference,version:active.version,note:$('caseNote').value};
    if(submit.value==='investigate'){payload.assignee=$('assignee').value;payload.priority=$('priority').value;payload.reason=$('reason').value;await api('investigate',payload);}
    else{payload.action=active.review==='open'?'resolve':'reopen';payload.reason=$('reason').value;await api('review',payload);}
    $('caseDialog').close();await refresh(activeBatch);notice('Case decision saved. Ledger amounts remain unchanged.');
  }catch(err){$('caseMessage').textContent=err.message;$('caseMessage').hidden=false;if(err.message.includes('case changed')){await refresh(activeBatch);$('caseMessage').textContent=err.message+' Close and reopen the case to continue.';}}
  finally{setBusy(submit,false);}
}
function downloadFiltered(kind){
  if(!batch)return;const f=filters[kind];const params=new URLSearchParams({q:f.q,review:f.review,outcome:f.outcome,severity:f.severity,cases:kind==='cases'?'1':''});const a=el('a');a.href='/api/batches/'+batch.id+'/export?'+params.toString();document.body.append(a);a.click();a.remove();
}
async function ask(q){
  if(!batch){notice('Select a batch first.',true);return;}
  const id=batch.id;const chat=$('chat');chat.append(el('div',q,'bubble user'));const wait=el('div','Analyzing selected batch…','bubble bot');chat.append(wait);chat.scrollTop=chat.scrollHeight;
  try{const r=await api('ask',{batch:id,question:q});if(batch?.id===id)wait.textContent=r.answer;}catch(e){wait.textContent=e.message;}chat.scrollTop=chat.scrollHeight;
}
async function initialize(){
  try{const s=await api('session');$('demoHint').hidden=!s.demo;if(s.user)await showWorkspace(s.user);else showLogin();}catch(e){showLogin();$('loginError').hidden=false;$('loginError').textContent=e.message;}
}
$('loginForm').onsubmit=async e=>{e.preventDefault();const b=e.submitter;setBusy(b,true);$('loginError').hidden=true;try{const r=await api('login',{username:$('loginUser').value,password:$('loginPassword').value});$('loginPassword').value='';await showWorkspace(r.user);}catch(err){$('loginError').textContent=err.message;$('loginError').hidden=false;}finally{setBusy(b,false);}};
$('demoFill').onclick=()=>{$('loginUser').value='admin';$('loginPassword').value='SettleTraceDemo123';};
$('logout').onclick=()=>run(async()=>{await api('logout',{});showLogin();},$('logout'));
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>showView(b.dataset.view));
document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>showView(b.dataset.go));
document.querySelectorAll('.sample').forEach(b=>b.onclick=()=>ingest(b.dataset.sample,b));
$('menu').onclick=()=>$('sidebar').classList.toggle('show');
$('theme').onclick=()=>{const t=document.documentElement.dataset.theme==='dark'?'light':'dark';document.documentElement.dataset.theme=t;try{localStorage.setItem('st_theme',t);}catch{}if(batch&&view==='overview')renderOverview();};
try{document.documentElement.dataset.theme=localStorage.getItem('st_theme')==='dark'?'dark':'light';}catch{}
$('batchSelect').onchange=()=>run(()=>refresh($('batchSelect').value));
$('refresh').onclick=()=>run(()=>refresh(),$('refresh'));
$('uploadForm').onsubmit=e=>{e.preventDefault();run(async()=>{const a=$('orders').files[0],b=$('bank').files[0];if(!a||!b)throw Error('Select both CSV files.');if(a.size+b.size>30*1024*1024)throw Error('Combined CSV limit: 30 MiB via browser.');let r=await api('import',{orders:await a.text(),bank:await b.text()});await refresh(r.id);showView('overview');notice(r.created?'CSV files reconciled successfully.':'Existing batch opened — review history preserved.');},e.submitter);};
$('exportFiltered').onclick=()=>downloadFiltered('reconciliation');
$('exportCases').onclick=()=>downloadFiltered('cases');
$('closeCase').onclick=()=>$('caseDialog').close();
$('caseForm').onsubmit=submitCase;
$('matchingForm').onsubmit=e=>{e.preventDefault();run(async()=>{if(!batch)throw Error('Select a batch.');const value=$('tolerance').value;if(!/^\d+(\.\d{1,2})?$/.test(value))throw Error('Use a nonnegative amount with up to two decimal places.');await api('configure',{batch:batch.id,tolerance:Math.round(Number(value)*100),date_window:Number($('dateWindow').value)});await refresh(batch.id);$('matches').textContent='Policy saved. Run Find suggestions again.';notice('Matching policy saved. Exact financial evidence is unchanged.');},e.submitter);};
$('findMatches').onclick=()=>run(async()=>{if(!batch)throw Error('Select a batch.');const id=batch.id;$('matches').textContent='Analyzing unmatched references…';const rows=await api('batches/'+id+'/suggestions');if(batch?.id!==id)return;if(!rows.length){$('matches').textContent='No suggestions found under the current matching policy. Exact discrepancies remain visible.';return;}replace('matches',el('p',rows.length+' candidate links · Manual review only'),table(['Missing order','Orphan deposit','Expected','Received','Confidence','Evidence','Action'],rows.map(r=>[r.order,r.deposit,money(r.expected),money(r.received),r.confidence+'/100',el('span',r.evidence,'long'),button('Inspect order',()=>openCase(batch.items.find(i=>i.reference===r.order)),'secondary compact')])));},$('findMatches'));
$('runML').onclick=()=>run(async()=>{if(!batch)throw Error('Select a batch.');const id=batch.id;$('mlResult').textContent='Running model on selected batch…';const r=await api('anomalies',{batch:id});if(batch?.id!==id)return;$('mlResult').textContent=r.message;if(r.available){$('mlResult').append(el('p',r.flagged+' flagged references'),table(['Reference','Model score','Finding'],r.items.map(i=>[i.reference,i.score,tag(i.outcome)])));}},$('runML'));
$('askForm').onsubmit=e=>{e.preventDefault();const q=$('question').value.trim();if(q){$('question').value='';ask(q);}};
document.querySelectorAll('.prompt').forEach(b=>b.onclick=()=>ask(b.textContent));
$('passwordForm').onsubmit=e=>{e.preventDefault();run(async()=>{await api('password',{current:$('oldPassword').value,new:$('newPassword').value});$('passwordForm').reset();showLogin();$('loginError').textContent='Password changed. Sign in again.';$('loginError').hidden=false;},e.submitter);};
$('createUserForm').onsubmit=e=>{e.preventDefault();run(async()=>{await api('users',{username:$('newUser').value,password:$('initialPassword').value,role:$('newRole').value});$('createUserForm').reset();users=await api('users');renderUsers();notice('Account created successfully.');},e.submitter);};
initialize();

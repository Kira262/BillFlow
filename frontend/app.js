'use strict';
const $=id=>document.getElementById(id);
function node(tag,text,cls){const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n}
const jobs=[];
let active=null,busy=false,masterBusy=false,columns=[],labels={},masterCount=0,masterBatch=false,info=null,config=null;
let nearExpiryMonths=6,supplierCodeMode=false;
let sourceImage=null,sourcePage=null,sourceJob=null,sourceLoading=false,viewId=0;
function notice(text=''){$('message').textContent=text;$('message').hidden=!text}
function preferenceHeaders(){
 return {'X-BillFlow-Expiry-Window':String(nearExpiryMonths),'X-BillFlow-Supplier-Codes':supplierCodeMode?'true':'false'}
}
async function api(path,body={},binary=false,extraHeaders={}){
 const res=await fetch('/'+path,{method:'POST',headers:{...preferenceHeaders(),...extraHeaders,'X-BillFlow':document.querySelector('meta[name=session]').content},body:body instanceof Blob?body:JSON.stringify(body)});
 if(!res.ok){
  const d=await res.json();
  const err=Error(d.error||'Reopen the local page from the terminal.');
  err.needsBillDate=!!d.needsBillDate;
  err.needsPurchaseDate=!!d.needsPurchaseDate;
  err.needsSchemeTest=!!d.needsSchemeTest;
  err.needsDuplicateConfirmation=!!d.needsDuplicateConfirmation;
  err.needsGrandTotalPage=!!d.needsGrandTotalPage;
  err.candidatePages=d.candidatePages||[];
  throw err;
 }
 return binary?res.blob():res.json();
}
function save(blob,name){
 const url=URL.createObjectURL(blob),a=node('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),6000);
}
function cloudSelected(){return $('engine').value==='openai'}
function autoSelected(){return $('engine').value==='auto'}
function rowHasValues(row){
 return Object.values(row?.values||{}).some(value=>value!=null&&String(value).trim()!=='');
}
function visibleRows(j){
 if(!j?.doc)return [];
 return j.doc.rows.map((row,index)=>({row,index}))
  .filter(({row,index})=>rowHasValues(row)||j.keepBlankIndex===index);
}
function tableRow(index){
 return Array.from(document.querySelectorAll('#table tbody tr'))
  .find(row=>Number(row.dataset.rowIndex)===index);
}
function ready(){
 const mode=$('engine').value;
 return mode==='openai'?info?.openai:mode==='auto'?info?.engine||info?.openai:info?.engine;
}
function engineChanged(){
 const cloud=cloudSelected();
 $('health').classList.toggle('paid',cloud);
 $('health').textContent=cloud?(info?.openai?'GPT-6.1 Terra · Paid':'API key required'):autoSelected()
  ?(info?.openai?'Auto OCR · Paid fallback available':'Auto OCR · Local only; no API key')
  :(info?.engine?'Local OCR · ₹0 API':'Local OCR unavailable');
 $('engineNote').textContent=cloud
  ?(info?.openai?'Sends each confirmed photo to OpenAI. Ruled rows may be separated and numbered. API charges apply.':'Open Start-OpenAI.cmd and enter your API key in the terminal.')
  :autoSelected()
   ?'Runs local OCR first. Missing supplier/invoice details, uncertain required fields, or ordinary line arithmetic mismatches may trigger paid OCR. Low-confidence batch, pack, or expiry stays local for review.'
   :(info?.engine?'Photos stay on this PC.':'Run Setup.cmd to install Tesseract or choose Auto / GPT-6.1 Terra.');
 queue();
}
$('engine').onchange=engineChanged;
$('navToggle').onclick=()=>{
 const expanded=$('layout').classList.toggle('sidebar-collapsed')===false;
 $('navToggle').setAttribute('aria-expanded',String(expanded));
 $('navToggle').setAttribute('aria-label',expanded?'Collapse sidebar':'Expand sidebar');
 $('navToggle').title=expanded?'Collapse sidebar':'Expand sidebar';
};
$('recheck').onclick=()=>{
 if(busy||!active?.file)return;
 if(!info?.engine)return notice('Local recheck needs Tesseract 5 with English. Run Setup.cmd and restart BillFlow.');
 if(active.dirty&&!confirm('Replace this in-memory review with a fresh local recheck?'))return;
 $('recheckFile').click()
};
$('recheckFile').onchange=async e=>{
 const file=e.target.files[0],j=active;e.target.value='';
 if(!file||busy||!j?.file)return;
 if(file.size>8*1024*1024)return notice('Choose a review file under 8 MB.');
 busy=true;j.scanning=true;j.cloud=false;queue();
 notice('Checking the photo and saved readings locally. No API charge.');
 try{
  const d=await api('recheck',new Blob([j.file,file]),false,{'X-Photo-Bytes':String(j.file.size)});
  for(const row of d.rows)row.initial={...row.values};
  clearTimeout(j.timer);j.doc=d;j.original=d.rows.length;j.selected=0;j.keepBlankIndex=null;j.revision++;j.dirty=false;j.error='';
  await recall(j);
  if(active===j)notice('Local recheck complete. Verify highlighted identifiers against the photo.');
 }catch(error){if(active===j)notice(error.message)}
 finally{
  const msg=$('message').textContent;
  j.scanning=false;busy=false;queue();
  if(active===j){display();notice(msg)}
 }
};
function queue(){
 $('engine').disabled=busy||!info;
 for(const n of [20,40])$('demo'+n).disabled=busy||!info?.engine;
 $('count').textContent=jobs.length;
 const pending=jobs.filter(j=>!j.doc&&!j.scanning&&!j.error&&!j.mergeNeedsTotalPage).length;
 const selected=jobs.filter(j=>j.mergeSelected);
 $('run').disabled=busy||!pending||!ready();
 $('run').textContent=busy?'Scanning…':pending?'Scan queue ('+pending+')':'Scan queue';
 $('combine').disabled=busy||selected.length<2||selected.length>6||selected.some(j=>!j.file||j.doc||j.pages||j.scanning||j.error);
 $('combine').textContent=selected.length>6?'Select 6 or fewer photos':'Combine selected as one invoice';
 $('summary').disabled=!jobs.some(j=>j.doc||j.error);
 $('queue').replaceChildren();
 for(const [i,j] of jobs.entries()){
  const entry=node('div',null,'queueEntry');
  if(j.file&&!j.pages){
   const label=node('label',null,'queueSelect'),check=node('input');
   check.type='checkbox';check.checked=!!j.mergeSelected;
   check.disabled=busy||!!j.doc||j.scanning||!!j.error;
   check.setAttribute('aria-label','Select '+j.name+' to combine as an invoice page');
   check.onchange=()=>{j.mergeSelected=check.checked;queue()};
   label.append(check);entry.append(label);
  }
  const b=node('button',null,'job'+(active===j?' active':''));
  const status=j.scanning
   ?(j.pages?'Reading page '+(j.pageProgress||1)+' of '+j.pages.length+'…':j.engine==='openai'?'Reading with GPT-6.1 Terra…':j.engine==='auto'?'Reading locally; checking quality…':'Reading locally…')
   :j.error?'Check photo':j.doc?j.doc.rows.length+' rows · '+j.doc.elapsed+' s'+(j.doc.auto?.route==='openai'?' · Auto paid fallback':'')+(j.dirty?' · edited':'')
   :j.pages?j.pages.length+' pages · '+(j.mergeNeedsTotalPage?'Select grand-total page':j.mergeError||'Ready to scan')
   :'Ready to scan';
  b.append(node('b',(i+1)+'. '+j.name),node('span',status));
  b.onclick=()=>{active=j;display()};entry.append(b);$('queue').append(entry);
 }
 if(!jobs.length)$('queue').append(node('p','No photos added yet'));
 renderPageOrder();
 $('recheck').disabled=busy||!active?.file||!!active?.pages;
 $('remove').disabled=busy;
 $('scanOne').disabled=busy||!!active?.mergeNeedsTotalPage||!(active?.demo?info?.engine:ready());
 $('rotate').disabled=$('scanOne').disabled||!!active?.pages;
 $('master').disabled=busy||masterBusy;
 $('masterName').textContent=masterCount?'Master · '+masterCount.toLocaleString():'Product master';
}
function renderPageOrder(){
 const area=$('pageOrder'),j=active;
 area.replaceChildren();area.hidden=!j?.pages;
 if(!j?.pages)return;
 area.append(node('strong','Invoice pages · '+j.pages.length));
 area.append(node('p',j.pageDocs?.length?'Scanned in this order. Reordering rebuilds the merge.':'Arrange pages in printed order before scanning.','fine'));
 for(const [index,page] of j.pages.entries()){
  const line=node('div',null,'pageItem');
  line.append(node('span','Page '+(index+1)+' · '+page.name));
  for(const [offset,label] of [[-1,'↑'],[1,'↓']]){
   const move=node('button',label);move.type='button';
   move.disabled=busy||j.scanning||index+offset<0||index+offset>=j.pages.length;
   move.title=offset<0?'Move page earlier':'Move page later';
   move.onclick=()=>{
    const target=index+offset;
    [j.pages[index],j.pages[target]]=[j.pages[target],j.pages[index]];
    if(j.pageDocs?.length===j.pages.length)
     [j.pageDocs[index],j.pageDocs[target]]=[j.pageDocs[target],j.pageDocs[index]];
    j.doc=null;j.grandTotalPage=null;j.mergeNeedsTotalPage=false;j.mergeCandidates=[];j.mergeError='';
    display();
    if(j.pageDocs?.length===j.pages.length)mergeScans(j);
   };
   line.append(move);
  }
  area.append(line);
 }
 if(j.mergeNeedsTotalPage&&j.pageDocs?.length===j.pages.length){
  const wrap=node('label','Choose the page showing the grand total','fine');
  wrap.id='grandTotalChoice';
  const choice=node('select');choice.id='grandTotalSelect';
  const blank=node('option','Select a page');blank.value='';choice.append(blank);
  for(let i=1;i<=j.pages.length;i++){
   const option=node('option','Page '+i+(j.mergeCandidates.includes(i)?' · has a total':''));
   option.value=String(i);choice.append(option);
  }
  choice.value=String(j.grandTotalPage||'');
  choice.onchange=()=>{j.grandTotalPage=Number(choice.value)||null;j.mergeError='';queue()};
  area.append(wrap);
  const mergeButton=node('button','Merge invoice pages','primary');
  mergeButton.type='button';mergeButton.disabled=busy||!j.grandTotalPage;
  mergeButton.onclick=()=>mergeScans(j);area.append(mergeButton);
 }
 if(j.mergeError)area.append(node('p',j.mergeError,'fine'));
}
function enqueue(j){
 jobs.push({...j,selected:0,revision:0,dirty:false});
 if(!active)active=jobs[0];
}
async function add(files){
 let skipped=0,added=0;
 for(const file of files){
  if(!/\.(png|webp|jpe?g)$/i.test(file.name)||!file.size||file.size>40*1024**2||jobs.length>=60){skipped++;continue}
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()))).join('.');
  if(jobs.some(j=>(j.pages||[j]).some(page=>page.hash===hash))){skipped++;continue}
  enqueue({file,name:file.name,hash,url:URL.createObjectURL(file)});added++;
 }
 if(added)display();
 if(skipped)notice(skipped+' skipped. Check duplicates, file format, 40 MB size and the 60-photo queue limit.');
}
$('choose').onclick=$('add').onclick=()=>$('files').click();
$('files').onchange=e=>{add(Array.from(e.target.files)).catch(e=>notice(e.message));e.target.value=''};
function combineSelected(){
 const selected=jobs.filter(j=>j.mergeSelected);
 if(selected.length<2||selected.length>6)return notice('Select 2 to 6 unscanned photos to combine.');
 if(selected.some(j=>!j.file||j.doc||j.scanning||j.error))return notice('Only unscanned invoice photos can be combined.');
 const pages=selected.map(j=>({file:j.file,name:j.name,hash:j.hash,url:j.url}));
 const combined={name:'Combined invoice · '+pages.length+' pages',pages,mergeSelected:false};
 for(const item of selected)jobs.splice(jobs.indexOf(item),1);
 jobs.push(combined);active=combined;display();
}
$('combine').onclick=combineSelected;
document.ondragover=e=>{e.preventDefault();document.body.classList.add('drag')};
document.ondragleave=()=>document.body.classList.remove('drag');
document.ondrop=e=>{e.preventDefault();document.body.classList.remove('drag');if(!$('mapping').open&&!$('viewer').open&&!$('audit').open)add(e.dataTransfer.files).catch(e=>notice(e.message))};
for(const size of [20,40])$('demo'+size).onclick=()=>{
 if(busy||!info?.engine)return;
 enqueue({demo:size,name:'Sample · '+size+' items'});active=jobs.at(-1);display();run([active]);
};
$('remove').onclick=()=>{
 const j=active;
 if(busy||!j||j.dirty&&!confirm('Remove this edited invoice from memory? The original photo will stay unchanged.'))return;
 for(const page of j.pages||[j])if(page.url)URL.revokeObjectURL(page.url);
 jobs.splice(jobs.indexOf(j),1);active=jobs[0]||null;display();
};
async function run(list,turn='auto'){
 if(busy||!list.length)return;
 const selected=$('engine').value;
 const paidCount=list.filter(j=>!j.demo).reduce((count,j)=>count+(j.pages?.length||1),0);
 if(!ready())return;
 if(selected==='openai'&&paidCount&&!confirm('Send '+paidCount+' invoice photo(s) to OpenAI for GPT-6.1 Terra OCR? Ruled rows may be separated and numbered in the uploaded copy. Each scan or rescan may incur API charges. Only send invoices you are authorised to share.'))return;
 busy=true;queue();
 for(const j of list){
  const mode=j.demo?'local':selected;
  j.scanning=true;j.engine=mode;j.cloud=mode==='openai';j.error='';if(active===j&&!j.doc)display();else queue();
  try{
   let d;
   if(j.pages){
    const pageDocs=[];
    j.pageProgress=1;queue();
    for(const [index,page] of j.pages.entries()){
     j.pageProgress=index+1;queue();
     const query='?turn='+turn+'&page='+(index+1)+(mode==='local'?'':'&engine='+mode);
     const scanned=await api('read'+query,page.file,false,mode==='openai'?{'X-BillFlow-Cloud':'confirm'}:{});
     for(const row of scanned.rows)row.initial={...row.values};
     pageDocs.push(scanned);
    }
    j.pageDocs=pageDocs;
    d=await requestMerge(j);
   }else{
    d=await api((j.demo?'sample'+j.demo:'read')+'?turn='+turn+'&page=1'+(mode==='local'?'':'&engine='+mode),j.file||{},false,mode==='openai'?{'X-BillFlow-Cloud':'confirm'}:{});
    for(const row of d.rows)row.initial={...row.values};
   }
   for(const row of d.rows)if(!row.initial)row.initial={...row.values};
   j.doc=d;j.cloud=!!d.cloud;j.original=d.rows.length;j.selected=0;j.keepBlankIndex=null;j.revision++;j.dirty=false;
   j.grandTotalPage=d.grand_total_page||null;j.mergeNeedsTotalPage=false;j.mergeError='';j.mergeCandidates=[];
   await recall(j);
  }catch(e){
   j.scanning=false;
   if(e.needsGrandTotalPage&&j.pages){
    j.mergeNeedsTotalPage=true;j.mergeCandidates=e.candidatePages.length?e.candidatePages:j.pages.map((_,index)=>index+1);
    j.mergeError='';j.error='';
   }else if(j.pages){
    j.mergeError=e.message;j.error='';
   }else if(!j.doc)j.error=e.message;
   if(active===j)display();else queue();
   if(j.doc&&!e.needsGrandTotalPage)notice('Rescan failed. Previous rows kept. '+e.message);
   if(mode==='openai'&&!e.needsGrandTotalPage){notice((j.doc?'Previous rows kept. ':'')+'Cloud scan stopped. '+e.message);break}
   if(e.needsGrandTotalPage)continue;
   continue;
  }
  j.scanning=false;
  if(active===j)display();else queue();
 }
 busy=false;queue();
 if(active?.doc)$('scanOne').textContent='Rescan';
}
async function requestMerge(j){
 const pages=j.pageDocs.map(({meta,details,totals,rows,fields,layout,method,cloud,elapsed,auto})=>
  ({meta,details,totals,rows,fields,layout,method,cloud,elapsed,auto}));
 return api('merge',{pages,grand_total_page:j.grandTotalPage||null});
}
async function mergeScans(j){
 if(busy||!j?.pages||j.pageDocs?.length!==j.pages.length)return;
 busy=true;j.scanning=true;j.mergeError='';queue();
 try{
  const d=await requestMerge(j);
  for(const row of d.rows)if(!row.initial)row.initial={...row.values};
  j.doc=d;j.cloud=!!d.cloud;j.original=d.rows.length;j.selected=0;j.keepBlankIndex=null;
  j.revision++;j.dirty=false;j.grandTotalPage=d.grand_total_page||null;
  j.mergeNeedsTotalPage=false;j.mergeCandidates=[];await recall(j);
 }catch(error){
  if(error.needsGrandTotalPage){
   j.mergeNeedsTotalPage=true;j.mergeCandidates=error.candidatePages.length
    ?error.candidatePages:j.pages.map((_,index)=>index+1);
  }else j.mergeError=error.message;
  if(active===j)notice(error.message);
 }finally{
  j.scanning=false;busy=false;queue();
  if(active===j)display();
 }
}
function rescan(turn){
 if(active.dirty&&!confirm('Rescan and replace edits on this invoice?'))return;
 run([active],turn)
}
$('run').onclick=()=>run(jobs.filter(j=>!j.doc&&!j.error));
$('scanOne').onclick=()=>rescan('auto');
$('rotate').onclick=()=>rescan((active.doc.turn+1)%4);
function display(){
 ++viewId;queue();notice();sourceImage=null;sourcePage=null;sourceJob=null;sourceLoading=false;
 $('home').hidden=!!active;$('document').hidden=!active;
 if(!active)return;
 const j=active,d=j.doc;
 $('filename').textContent=j.name;
 $('eyebrow').textContent=(j.demo?'SYNTHETIC SAMPLE':j.pages?'COMBINED INVOICE · '+j.pages.length+' PAGES':'SOURCE IMAGE')+'  /  '+(jobs.indexOf(j)+1)+' OF '+jobs.length;
 $('review').hidden=!d;$('waiting').hidden=!!d;
 $('scanOne').textContent=j.scanning?'Scanning…':d?j.pages?'Rescan pages':'Rescan':'Scan invoice';
 if(!d){
  const preview=j.pages?.[0]?.url||j.url;
  $('status').textContent=j.error||j.mergeError|| (j.scanning?(j.pages?'Reading page '+(j.pageProgress||1)+' of '+j.pages.length+'…':j.cloud?'Reading this photo with GPT-6.1 Terra…':'Finding headings and product rows on this computer…'):'Ready. Use Scan invoice for this photo or Scan queue for all pending photos.');
  $('preview').hidden=!preview;if(preview)$('preview').src=preview;return;
 }
 if(!d.rows.length)notice('No reliable product rows detected. Check the photo orientation, rescan a clearer copy or enter rows manually.');
 for(const k of ['company','invoice','month']){
  $(k).value=d.meta[k];$(k).oninput=()=>{d.meta[k]=$(k).value;changed(j)};
 }
 const purchase=$('purchaseDate');
 purchase.value=d.details.purchase_date||'';
 purchase.oninput=()=>{d.details.purchase_date=purchase.value.trim();changed(j)};
 const bill=$('billDate');
 bill.value=d.details.bill_date||'';
 bill.oninput=()=>{
  d.details.bill_date=bill.value.trim();
  const month=billMonth(d.details.bill_date);
  if(month)d.meta.month=$('month').value=month;
  changed(j);
 };
 $('company').onchange=()=>recall(j);
 invoiceInputs(j);
 $('method').textContent='Read by '+d.method+' · '+d.fields.map(k=>labels[k]).join(' / ')+'.';
 paintTable();update();
}
const reusable=['name','pack','item_code','hsn','manufacturer'];
function sourceFields(row){
 return row.initial?Object.fromEntries(reusable.map(k=>[k,row.initial[k]||''])):null
}
function pendingEdits(j){
 if(!j?.doc||j.demo)return [];
 return j.doc.rows.flatMap((row,i)=>{
  if(!row.initial?.name?.trim())return [];
  return reusable.filter(k=>row.values[k].trim()&&row.initial[k].trim()!==row.values[k].trim()&&row.learned?.[k]!==row.values[k].trim())
   .map(k=>({i,k,value:row.values[k].trim(),source:sourceFields(row)}));
 });
}
function displayMemory(j){
 const area=$('learned'),d=j.doc;
 area.replaceChildren();area.hidden=true;
 $('remember').hidden=!!j.demo;
 if(j.demo)return;
 const n=pendingEdits(j).length;
 $('remember').textContent=n?'Remember corrections ('+n+')':'Remember corrections';
 if(j.memoryError){area.hidden=false;area.append(node('span',j.memoryError));return}
 if(j.memoryCompany!==d.meta.company)return;
 const options=r=>Object.entries(r.learned||{}).filter(([k,value])=>r.values[k]===r.initial[k]&&value!==r.values[k]);
 const first=d.rows.findIndex(r=>options(r).length);
 if(first<0)return;
 if(j.selected<0||!d.rows[j.selected])return;
 area.hidden=false;
 const row=d.rows[j.selected], choices=options(row);
 if(!choices.length){
  const go=node('button','Saved suggestion on line '+(first+1));
  go.onclick=()=>select(first,true);area.append(go);return
 }
 area.append(node('strong','Saved for this supplier'));
 for(const [k,value] of choices){
  const use=node('button','Use '+labels[k]+' · '+value);
  use.onclick=()=>{
   const input=tableRow(j.selected)?.querySelector('input[data-key="'+k+'"]');
   if(!input)return;
   input.value=value;input.dispatchEvent(new Event('input'));displayMemory(j)
  };
  area.append(use)
 }
 const ignore=node('button','Skip this line');
 ignore.onclick=()=>{row.learned={};displayMemory(j)};
 area.append(ignore)
}
async function recall(j){
 if(!j?.doc||j.demo)return;
 const d=j.doc,rows=d.rows.slice(),company=d.meta.company;
 const token=j.matchToken=Symbol();
 j.memoryCompany=null;j.memoryError='';
 for(const row of rows)delete row.learned;
 if(company.trim()){
  try{
   const result=await api('memory/match',{company,rows:rows.map(sourceFields)});
   if(j.matchToken!==token||j.doc!==d||company!==d.meta.company)return;
   rows.forEach((row,i)=>row.learned=result.matches[i]);
   j.memoryCompany=company;
  }catch(e){if(j.matchToken===token)j.memoryError=e.message}
 }
 if(active===j&&j.doc===d)displayMemory(j)
}
$('closeMemory').onclick=()=>$('memoryDialog').close();
$('remember').onclick=()=>{
 const j=active, edits=pendingEdits(j), company=j.doc.meta.company.trim();
 if(!edits.length)return notice('Edit a scanned product name, pack, HSN, item code or manufacturer first.');
 if(!company)return notice('Enter the supplier before saving corrections.');
 const host=$('memoryRows'),saveButton=$('saveMemory');
 $('memoryTitle').textContent='Remember for '+company;
 $('memoryNote').textContent='Check the changes to suggest on future scans. Only selected product details are stored on this PC.';
 host.replaceChildren();saveButton.hidden=false;saveButton.disabled=false;
 for(const edit of edits){
  const box=node('div'),label=node('label'),check=edit.check=node('input');
  check.type='checkbox';check.checked=true;
  label.append(check,node('span','Line '+(edit.i+1)+' · '+edit.source.name+' · '+labels[edit.k]+'  '+(edit.source[edit.k]||'(blank)')+' → '+edit.value));
  box.append(label);host.append(box)
 }
 saveButton.onclick=async()=>{
  const grouped=new Map();
  for(const x of edits.filter(e=>e.check.checked)){
   if(!grouped.has(x.i))grouped.set(x.i,{source:x.source,changes:{}});
   grouped.get(x.i).changes[x.k]=x.value
  }
  if(!grouped.size){$('memoryNote').textContent='Select a correction first.';return}
  saveButton.disabled=true;
  try{
   const result=await api('memory/save',{company,rows:[...grouped.values()]});
   $('memoryDialog').close();notice(result.saved+' correction(s) saved on this PC.');
   await Promise.all(jobs.map(recall))
  }catch(e){$('memoryNote').textContent=e.message}
  finally{saveButton.disabled=false}
 };
 $('memoryDialog').showModal()
};
$('manageMemory').onclick=async()=>{
 try{
  const {rules}=await api('memory/list');
  $('memoryTitle').textContent='Saved corrections';
  $('memoryNote').textContent=rules.length?'Forgetting a suggestion leaves current edits intact.':'No corrections saved yet.';
  $('saveMemory').hidden=true;
  const host=$('memoryRows');host.replaceChildren();
  for(const r of rules){
   const box=node('div',null,'bar'),forget=node('button','Forget');
   box.append(node('span',[r.company,r.name,r.pack,r.code,r.maker,labels[r.key]+' '+(r.before||'(blank)')+' → '+r.value].filter(Boolean).join(' · '),'fill'),forget);
   forget.onclick=async()=>{
    if(!confirm('Forget this saved correction?'))return;
    try{await api('memory/forget',{id:r.id});box.remove();await Promise.all(jobs.map(recall))}
    catch(e){$('memoryNote').textContent=e.message}
   };
   host.append(box)
  }
  $('memoryDialog').showModal()
 }catch(e){notice(e.message)}
};

function drawBand(){
 const c=$('band'),j=active,r=j?.doc?.rows[j.selected];
 c.hidden=!r||!sourceImage;if(c.hidden)return;
 const w=sourceImage.naturalWidth;
 if(!r.band){
  c.classList.add('full-photo');
  c.width=w;c.height=sourceImage.naturalHeight;
  c.getContext('2d').drawImage(sourceImage,0,0);
  c.setAttribute('aria-label','Full source photo; a row-specific crop is unavailable for line '+(j.selected+1));
  return;
 }
 c.classList.remove('full-photo');
 const pageDoc=j.pages?j.pageDocs?.[(r.page_number||1)-1]:j.doc;
 const bands=[pageDoc?.head,r.band].filter(x=>x?.length===2);
 c.width=w;c.height=bands.reduce((n,b)=>n+b[1]-b[0]+8,0);
 const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);let top=0;
 for(const [a,b] of bands){g.drawImage(sourceImage,0,a,w,b-a,0,top,w,b-a);top+=b-a+8}
 c.setAttribute('aria-label','Source row crop for invoice line '+(j.selected+1));
}
function loadSource(j,row){
 const pageNumber=j.pages?(row?.page_number||1):1;
 const pageDoc=j.pages?j.pageDocs?.[pageNumber-1]:j.doc;
 const encoded=pageDoc?.page;
 if(sourceJob===j&&sourcePage===pageNumber){
  if(sourceImage)drawBand();
  if(sourceImage||sourceLoading)return;
 }
 sourceImage=null;sourceJob=j;sourcePage=pageNumber;sourceLoading=false;
 const id=++viewId;
 if(!encoded){$('full').removeAttribute('src');drawBand();return}
 const image=new Image();
 image.onload=()=>{
  sourceLoading=false;
  if(id===viewId&&active===j&&sourcePage===pageNumber){
   sourceImage=image;$('full').src=image.src;drawBand();
  }
 };
 image.onerror=()=>{sourceLoading=false};
 sourceLoading=true;
 image.src='data:image/jpeg;base64,'+encoded;
}
function select(i,scroll=false){
 if(!active?.doc)return;
 const j=active,d=j.doc;
 if(j.keepBlankIndex!=null&&i!==j.keepBlankIndex&&!rowHasValues(d.rows[j.keepBlankIndex])){
  j.keepBlankIndex=null;
  paintTable();
 }
 const visible=visibleRows(j);
 if(!visible.length){
  j.selected=-1;
  loadSource(j,null);
  $('selected').textContent='No populated item rows';
  $('prev').disabled=true;$('next').disabled=true;$('delete').disabled=true;$('csv').disabled=true;
  $('addToMaster').hidden=true;$('alerts').replaceChildren();drawBand();showMapping(d,null);
  $('referenceFields').hidden=true;$('repeatRate').value='';$('sourceOrder').value='';
  displayMemory(j);
  return;
 }
 let position=visible.findIndex(item=>item.index===i);
 if(position<0){
  position=visible.findIndex(item=>item.index>i);
  if(position<0)position=visible.length-1;
  i=visible[position].index;
 }
 j.selected=i;
 loadSource(j,d.rows[i]);
 const selectedRow=tableRow(i);
 document.querySelectorAll('#table tbody tr[data-row-index]').forEach(row=>
  row.classList.toggle('current',Number(row.dataset.rowIndex)===i));
 if(scroll&&selectedRow)selectedRow.scrollIntoView({block:'nearest',inline:'nearest'});
 const rowData=d.rows[i];
 $('selected').textContent=(rowData.band?'Source row':'Full photo')+' · Item '+(position+1)+' of '+visible.length+
  (j.pages?' · page '+(rowData.page_number||1):'')+' · source line '+(i+1)+(rowData.band?'':' · row crop unavailable');
 $('prev').disabled=position===0;$('next').disabled=position===visible.length-1;
 $('delete').disabled=false;$('csv').disabled=false;
 displayMemory(j);
 const report=d.reports[i],row=d.rows[i];
 const canAdd=masterCount&&report?.match==='unmatched';
 $('addToMaster').hidden=!canAdd;
 $('addToMaster').textContent='Add to master';
 const choiceLabel=$('masterChoiceLabel'),choice=$('masterChoice');
 choice.replaceChildren();
 const choices=report?.choices||[];
 choiceLabel.hidden=!choices.length;
 if(choices.length){
  const blank=node('option','-- Select product --');blank.value='';choice.append(blank);
  for(const product of choices){
   const option=node('option',product.pack+' · '+product.code+(product.hsn?' · HSN '+product.hsn:''));option.value=product.code;choice.append(option);
  }
  choice.value=rowData.master_selection||'';
  choice.onchange=()=>{rowData.master_selection=choice.value;changed(j)};
 }
 $('alerts').replaceChildren();drawBand();showMapping(d,row);
 $('referenceFields').hidden=!row;
 if(row){
  const repeat=$('repeatRate'), order=$('sourceOrder');
  repeat.value=row.repeat_rate||'0';
  order.value=row.source_order||'';
  order.placeholder=String(j.selected+1);
  repeat.onchange=()=>{row.repeat_rate=repeat.value;changed(j)};
  order.oninput=()=>{row.source_order=order.value.trim();changed(j)};
 }
 if(!row)return;
 const fix=row.pack_correction;
 if(fix&&fix.name===row.values.name&&fix.after===row.values.pack){
  $('alerts').append(node('span','Pack rule · OCR read '+fix.before+' → '+fix.after+'. Check the photo.','fine'));
 }
 if(!row.band)$('alerts').append(node('span',d.cloud?'GPT-6.1 Terra scan. Verify this row against Full photo.':'Manual row. Check the full photo.','fine'));
 if(!report){$('alerts').append(node('span','Checking…'));return}
 for(const [k,issues] of Object.entries(report.warnings)){
  const b=node('button',labels[k]+' · '+issues.join(' / '));
  b.onclick=()=>tableRow(j.selected)?.querySelector('input[data-key="'+k+'"]')?.focus();$('alerts').append(b);
  if(row.uncertain_fields?.includes(k)){
   const acknowledge=node('button','Confirm '+labels[k]+' against photo','alt');
   acknowledge.onclick=()=>{
    row.uncertain_fields=row.uncertain_fields.filter(field=>field!==k);
    changed(j);
   };
   $('alerts').append(acknowledge);
  }
  const alt=row.alternates?.[k];
  if(alt){
   const a=node('button','Use alternate '+labels[k]+': '+alt,'alt');
   a.onclick=()=>{const input=tableRow(j.selected)?.querySelector('input[data-key="'+k+'"]');if(!input)return;input.value=alt;input.dispatchEvent(new Event('input'));input.focus()};
   $('alerts').append(a);
   if(d.cloud){
    const keep=node('button','Keep current '+labels[k]);
    keep.onclick=()=>{delete row.alternates[k];changed(j)};
    $('alerts').append(keep);
   }
  }
 }
 if(!Object.keys(report.warnings).length)$('alerts').append(node('span','No automated flags. Verify every value against the photo.','fine'));
}
function openMasterAdd(){
 const j=active,row=j?.doc?.rows[j.selected],report=j?.doc?.reports[j.selected];
 if(!row||!masterCount)return notice('Connect a product master before adding an item.');
 if(report?.match!=='unmatched')return notice('This row is not eligible for a master addition.');
 $('newMasterName').value=row.values.name||'';
 $('newMasterCode').value='';
 $('newMasterPack').value=row.values.pack||'';
 $('newMasterHsn').value=row.values.hsn||'';
 $('newMasterBatch').value=row.values.batch||'';
 $('newMasterBatchLabel').hidden=!masterBatch;
 $('masterAddTitle').textContent='Add product to the local master';
 $('masterAddPrompt').textContent='Confirm the catalog details against the invoice or trusted product source. The supplier row and uploaded master file stay unchanged; this entry is saved locally.';
 $('saveMasterEntry').textContent='Confirm and add product';
 $('masterAddStatus').textContent='';
 $('saveMasterEntry').disabled=false;
 $('addMasterDialog').showModal();
 $('newMasterCode').focus();
}
$('addToMaster').onclick=openMasterAdd;
$('cancelMasterAdd').onclick=()=>$('addMasterDialog').close();
$('saveMasterEntry').onclick=async()=>{
 const status=$('masterAddStatus'),button=$('saveMasterEntry');
 if(!active?.doc?.rows[active.selected])return;
 button.disabled=true;status.textContent='Saving confirmed product locally…';
 try{
  const result=await api('master/add',{
   name:$('newMasterName').value,
   code:$('newMasterCode').value,
   pack:$('newMasterPack').value,
   hsn:$('newMasterHsn').value,
   ...(masterBatch?{batch:$('newMasterBatch').value}:{})
  });
  masterCount=result.count;
  masterBatch=Boolean(result.has_batch);
  const name=$('newMasterName').value.trim();
  const batch=$('newMasterBatch').value.trim();
  $('addMasterDialog').close();
  await refreshAssessments();
  notice(name+(masterBatch&&batch?' · batch '+batch:'')+' added to the local product master.');
 }catch(error){status.textContent=error.message}
 finally{button.disabled=false}
};
function changed(j){
 if(j===active)displayMemory(j);
 j.dirty=true;queue();j.revision++;const rev=j.revision;clearTimeout(j.timer);
 j.timer=setTimeout(async()=>{
  try{
   const {reports,balance}=await api('assess',payload(j.doc));
   if(rev===j.revision){j.doc.reports=reports;j.doc.balance=balance;if(active===j)update()}
  }catch(e){notice(e.message)}
 },240)
}
function payload(d){
 return {rows:d.rows,meta:d.meta,details:d.details,totals:d.totals,layout:d.layout,
  ...(d.merge_warnings?{merge_warnings:d.merge_warnings}:{})}
}
function paintTable(){
 const j=active,d=j.doc;
 const priority=['name','batch','exp','qty','rate'];
 columns=[...new Set([...priority,...d.fields,...info.fields])];
 const head=node('tr'),body=$('table').tBodies[0];body.replaceChildren();
 for(const t of ['#',...columns.map(k=>labels[k]),'Master code','Master HSN','Match'])head.append(node('th',t));
 $('table').tHead.replaceChildren(head);
 const visible=visibleRows(j);
 if(!visible.length){
  const tr=node('tr'),cell=node('td','No populated item rows. Use + Add row to enter an item.');
  cell.colSpan=columns.length+4;tr.append(cell);body.append(tr);return;
 }
 for(const {row:r,index:n} of visible){
  const tr=node('tr');tr.dataset.rowIndex=String(n);tr.append(node('td',j.pages?'P'+(r.page_number||1)+' · '+(n+1):n+1));
  tr.onclick=()=>select(n);
  for(const k of columns){
   const td=node('td'),field=node('input');field.value=r.values[k];field.dataset.key=k;
   field.autocomplete='off';field.spellcheck=false;field.maxLength=250;
   field.setAttribute('aria-label','Line '+(n+1)+' '+labels[k]);
   if(k==='exp')field.placeholder='MM-YY';
   field.onfocus=()=>select(n);field.oninput=()=>{
    const hadValues=rowHasValues(r);
    if(k==='name'&&r.pack_correction&&r.values.pack===r.pack_correction.after){
     r.values.pack=r.pack_correction.before;
     tr.querySelector('input[data-key="pack"]').value=r.values.pack;
    }
    if(k==='name'||k==='pack'){delete r.pack_correction;delete r.master_selection}
    r.values[k]=field.value;delete r.confidence[k];if(r.alternates)delete r.alternates[k];
    const hasValues=rowHasValues(r);
    if(hasValues&&j.keepBlankIndex===n)j.keepBlankIndex=null;
    if(hadValues&&!hasValues){paintTable();select(n)}
    changed(j);
   };
   td.append(field);tr.append(td);
  }
  for(let i=0;i<3;i++)tr.append(node('td',''));
  body.append(tr);
 }
}
function comparisonText(d){
 const x=d.comparison;
 let result='';
 if(x?.status==='cells')result=x.localRows+' physical rows checked by local OCR. Confirm highlighted disagreements against the photo.';
 else if(x?.status==='unverified')result='Local cells could not be reconciled. Verify the numbered photo rows and totals.';
 else if(x?.status==='unavailable')result='Local check unavailable. Install Tesseract for a second reading.';
 else if(x?.status==='failed')result='Local check failed. Verify against the photo.';
 else if(x){
  const count=d.rows.reduce((n,r)=>n+Object.keys(r.alternates||{}).length,0);
  result='Local check matched '+x.matched+' of '+x.total+' scanned rows · '+count+' alternatives'+(x.localRows!==x.total?' · Check row count, local OCR detected '+x.localRows:'');
 }
 return [d.auto?.message,result].filter(Boolean).join(' ');
}
function update(){
 const j=active,d=j.doc;
 const visible=visibleRows(j);
 showBalance(d.balance);
 $('comparison').textContent=comparisonText(d);
 const reports=visible.map(item=>d.reports[item.index]);
 const count=reports.filter(r=>r&&Object.keys(r.warnings).length).length;
 const modelFlags=visible.reduce((n,item)=>n+(item.row.uncertain_fields?.length||0),0);
 $('metrics').textContent=visible.length+' item rows · '+d.elapsed+' s · '+(d.cloud?'GPT-6.1 Terra · Paid API':'Local · ₹0 API cost')+
  (modelFlags?' · '+modelFlags+' model-marked uncertain':'')+' · Verify every value against photo';
 $('issues').textContent=count+' flagged';$('flag').disabled=!count;$('pharmabytes').disabled=!visible.length;
 visible.forEach(({index})=>{
  const r=d.reports[index],tr=tableRow(index);
  if(!r||!tr)return;
  const c=tr.cells;
  columns.forEach((k,i)=>{const td=c[1+i];td.classList.toggle('flag',!!r.warnings[k]);td.title=(r.warnings[k]||[]).join(' / ')});
  [r.master_code||'—',r.master_hsn||'—',r.match].forEach((s,i)=>c[1+columns.length+i].textContent=s);
 });
 select(j.selected);
}
function moveVisibleSelection(offset){
 const visible=visibleRows(active),position=visible.findIndex(item=>item.index===active.selected);
 const target=visible[position+offset];
 if(target)select(target.index,true);
}
$('prev').onclick=()=>moveVisibleSelection(-1);
$('next').onclick=()=>moveVisibleSelection(1);
$('flag').onclick=()=>{
 const visible=visibleRows(active),position=visible.findIndex(item=>item.index===active.selected);
 if(!visible.length)return;
 const start=Math.max(0,position);
 for(let k=1;k<=visible.length;k++){
  const index=visible[(start+k)%visible.length].index,report=active.doc.reports[index];
  if(report&&Object.keys(report.warnings).length){select(index,true);break}
 }
};
$('insert').onclick=()=>{
 const j=active,d=j.doc,i=j.selected>=0?j.selected+1:0;
 d.rows.splice(i,0,{values:Object.fromEntries(columns.map(k=>[k,''])),confidence:{},band:null,
  ...(j.pages?{page_number:d.rows[j.selected]?.page_number||1}:{})});d.reports.splice(i,0,null);
 j.keepBlankIndex=i;j.selected=i;changed(j);paintTable();update();select(i,true);
};
$('delete').onclick=()=>{
 const j=active;if(!confirm('Remove row '+(j.selected+1)+' from this draft?'))return;
 j.doc.rows.splice(j.selected,1);j.doc.reports.splice(j.selected,1);
 if(j.keepBlankIndex===j.selected)j.keepBlankIndex=null;
 else if(j.keepBlankIndex>j.selected)j.keepBlankIndex--;
 changed(j);paintTable();update()
};
$('zoom').onclick=()=>document.querySelector('.strip').classList.toggle('zoom');
$('viewZoom').onclick=()=>document.querySelector('.picture').classList.toggle('zoom');
$('openPage').onclick=()=>$('viewer').showModal();
$('closeView').onclick=()=>$('viewer').close();
$('csv').onclick=async()=>{
 const j=active,d=j.doc;
 try{
  const blob=await api('csv',payload(d),true);
  save(blob,'BillFlow-review-'+d.meta.invoice.replace(/[^a-zA-Z0-9_-]/g,'_')+'.csv');
  notice('Review CSV saved. Import code columns as text to keep leading zeros.');
 }catch(e){notice(e.message)}
};
$('summary').onclick=async()=>{
 try{
  const lines=['BillFlow | Review only | Check OpenAI usage for any paid scans'];
  for(const [i,j] of jobs.entries()){
   const d=j.doc,tag=(j.demo?'Sample ':'Photo ')+(i+1);
   if(!d){lines.push(tag+' | '+(j.error?'error':'pending'));continue}
   const rr=await api('check',{rows:d.rows});
   const flags=rr.map(r=>Object.keys(r.warnings));
   const rotation=j.pages?'combined '+j.pages.length+' pages':'rotated '+(d.turn*90)+' deg';
   lines.push(tag+' | '+d.method+' | '+d.elapsed+' s | '+rotation+' | detected '+j.original+' | current '+d.rows.length+' | edited '+(j.dirty?'yes':'no')+' | suggested '+rr.filter(r=>r.match==='suggestion').length+' | flagged '+flags.filter(a=>a.length).length);
   lines.push('Headers: '+d.fields.join(', '));
   if(d.comparison)lines.push(comparisonText(d));
   d.rows.forEach((row,n)=>{
    const edited=info.fields.filter(k=>row.initial&&row.initial[k]!==row.values[k]);
    if(edited.length)lines.push('Line '+(n+1)+' edited fields: '+edited.join(', '));
    const w=rr[n].warnings;
    const reasons=[];
    if(row.pack_correction)reasons.push('confirmed pack rule applied');
    if(w.hsn)reasons.push(!row.values.hsn.trim()?'HSN empty':w.hsn.includes('Check digits against source')?'HSN format':'HSN review');
    if(w.printed?.some(t=>t.startsWith('Check taxable basis')))reasons.push('line arithmetic mismatch');
    if(['scheme','scheme_amount','scd'].some(k=>w[k]))reasons.push('scheme review');
    if(Object.keys(row.alternates||{}).length)reasons.push('OCR disagreement');
    if(reasons.length)lines.push('Line '+(n+1)+' reasons: '+reasons.join(', '));
   });
   flags.forEach((a,k)=>{if(a.length)lines.push('Line '+(k+1)+' check: '+a.join(', '))});
  }
  save(new Blob([lines.join('\r\n')],{type:'text/plain'}),'BillFlow-local-summary.txt')
 }catch(e){notice(e.message)}
};
function options(sel,entries,chosen){
 sel.replaceChildren();
 for(const [value,label] of entries){const op=node('option',label);op.value=value;sel.append(op)}
 sel.value=chosen;
}
function headings(){
 const index=Number($('headerNo').value),row=config.rows[index],area=$('mapFields');area.replaceChildren();
 for(const [key,title] of Object.entries({name:'Product name *',code:'Product code *',pack:'Pack',hsn:'HSN',batch:'Batch'})){
  const label=node('label',title),sel=node('select');sel.id='map-'+key;
  options(sel,[[-1,'Unmapped'],...row.map((s,i)=>[i,(i+1)+' · '+(s||'(blank)').slice(0,90)])],config.guesses[index][key]);
  label.append(sel);area.append(label);
 }
}
function setConfig(c){
 config=c;
 options($('sheetNo'),c.sheets.map((s,i)=>[i,s]),c.sheet);
 options($('headerNo'),c.rows.map((r,i)=>[i,(i+1)+' · '+r.filter(Boolean).slice(0,4).join(' / ').slice(0,90)]),c.header);
 headings();$('config').hidden=false;
}
async function masterAction(fn){
 if(masterBusy)return;
 masterBusy=true;$('mapStatus').textContent='Reading locally…';
 for(const id of ['pick','cancel','apply','unlink','sheetNo','headerNo'])$(id).disabled=true;
 try{await fn();$('mapStatus').textContent=''}catch(e){$('mapStatus').textContent=e.message}
 finally{masterBusy=false;for(const id of ['pick','cancel','apply','unlink','sheetNo','headerNo'])$(id).disabled=false;queue()}
}
$('master').onclick=()=>{
 $('activeMaster').textContent=masterCount?masterCount+' locally saved products indexed.':'Connect your workbook to see code suggestions alongside supplier values.';
 $('config').hidden=true;$('unlink').hidden=!masterCount;$('mapStatus').textContent='';$('mapping').showModal();
};
$('pick').onclick=()=>$('book').click();
$('book').onchange=e=>{
 const f=e.target.files[0];e.target.value='';if(!f)return;
 $('config').hidden=true;
 masterAction(async()=>{if(!/\.(xlsx|xls|csv)$/i.test(f.name)||f.size>64*1024**2)throw Error('Use XLSX, XLS or CSV under 64 MB.');setConfig(await api('master.'+f.name.split('.').pop().toLowerCase(),f))})
};
$('sheetNo').onchange=()=>masterAction(async()=>setConfig(await api('sheet',{sheet:Number($('sheetNo').value)})));
$('headerNo').onchange=headings;
async function refreshAssessments(){
 for(const j of jobs)if(j.doc){
  clearTimeout(j.timer);j.revision++;
  Object.assign(j.doc,await api('assess',payload(j.doc)));
 }
 if(active?.doc){paintTable();update()}
 queue();
}
async function refreshMaster(data){
 masterCount=data.count;
 masterBatch=Boolean(data.has_batch);
 await refreshAssessments();
 $('mapping').close();if(active?.doc)update();queue();
}
$('apply').onclick=()=>masterAction(async()=>{
 const mapping=Object.fromEntries(['name','code','pack','hsn','batch'].map(k=>[k,Number($('map-'+k).value)]));
 await refreshMaster(await api('apply',{header:Number($('headerNo').value),mapping}));
});
$('unlink').onclick=()=>masterAction(async()=>refreshMaster(await api('disconnect')));
$('cancel').onclick=()=>$('mapping').close();
$('mapping').oncancel=e=>{if(masterBusy)e.preventDefault()};
$('mapping').onclose=()=>{config=null;$('mapFields').replaceChildren();$('headerNo').replaceChildren();$('sheetNo').replaceChildren();api('cancel').catch(()=>{})};
window.addEventListener('beforeunload',e=>{if(jobs.some(j=>j.dirty)){e.preventDefault();e.returnValue=''}});
async function init(){
 try{
  const savedWindow=localStorage.getItem('billflow.expiryWarningMonths');
  const savedSupplierMode=localStorage.getItem('billflow.supplierCodeMode');
  if(savedWindow!==null){
   if(!/^(?:0|[1-9][0-9]?)$/.test(savedWindow)||Number(savedWindow)>36)throw Error('Saved expiry warning setting is invalid. Choose a value from 0 to 36 months.');
   nearExpiryMonths=Number(savedWindow);
  }
  supplierCodeMode=savedSupplierMode==='true';
  $('expiryWindow').value=String(nearExpiryMonths);
  $('supplierCodes').checked=supplierCodeMode;
 }catch(e){notice(e.message)}
 $('expiryWindow').onchange=()=>{
  const value=$('expiryWindow').valueAsNumber;
  if(!Number.isInteger(value)||value<0||value>36){notice('Set the near-expiry warning window from 0 to 36 months.');return}
  try{localStorage.setItem('billflow.expiryWarningMonths',String(value))}
  catch(e){notice('Cannot save the expiry warning setting in this browser. '+e.message);return}
  nearExpiryMonths=value;notice();
  if(active?.doc)refreshAssessments().catch(error=>notice(error.message));
 };
 $('supplierCodes').onchange=()=>{
  const value=$('supplierCodes').checked;
  try{localStorage.setItem('billflow.supplierCodeMode',String(value))}
  catch(e){$('supplierCodes').checked=supplierCodeMode;notice('Cannot save the item-code setting in this browser. '+e.message);return}
  supplierCodeMode=value;
 };
 queue();
 try{
  info=await api('info');masterCount=info.count;masterBatch=Boolean(info.masterBatch);
  labels=Object.fromEntries(info.fields.map((k,i)=>[k,info.labels[i]]));
  columns=info.fields.slice();
  $('engine').value='auto';
  engineChanged();
 }catch(e){notice('Cannot connect to the local server. Run Start.cmd and open the new address.')}
}
const titles={units:'Units',gross:'Gross',discount:'Discount',taxable:'Taxable',tax_a:'Tax A',tax_b:'Tax B',adjustment:'Adjustment',total:'Total',difference:'Difference',payable:'Payable'};
function amounts(host,data){
 host.replaceChildren();
 for(const [k,v] of Object.entries(data)){
  const cell=node('div');
  cell.append(node('span',titles[k]||k),node('strong',(k==='units'?'':'₹')+v));
  if(k==='difference')cell.className=Number(v)===0?'ok':'warn';
  host.append(cell);
 }
}
function issues(host,items,errors=[]){
 host.replaceChildren();
 for(const e of errors)host.append(node('p',e,'err'));
 for(const s of items)host.append(node('p',s));
}
function showBalance(b){
 if(!b)return;
 const a=b.amounts, status=$('balanceLine');
 const diff=a.difference;
 status.textContent=diff==null?(a.taxable?'Taxable ₹'+a.taxable+' · Check footer':'Check inputs'):
  Number(diff)===0?'₹'+a.total+' · Totals agree':'₹'+a.total+' · Difference ₹'+diff;
 if(b.warnings.length)status.textContent+=' · '+b.warnings.length+' to check';
 status.className=b.warnings.length?'warn':'ok';
 amounts($('balanceNumbers'),a);issues($('balanceWarnings'),b.warnings);
}
function billMonth(value){
 const m=value.match(/^\d{1,2}[-/.](0?[1-9]|1[012])[-/.](\d{4}|\d{2})$/);
 if(m)return m[1].padStart(2,'0')+'-'+(m[2].length===2?'20':'')+m[2];
 const iso=value.match(/^(\d{4})-(0[1-9]|1[012])-\d{1,2}$/);
 return iso?iso[2]+'-'+iso[1]:'';
}
function invoiceInputs(j){
 const d=j.doc;
 for(const [id,data,defs] of [['detailFields',d.details,{supplier_code:'Supplier code',purchase_number:'Purchase no.'}],['footerFields',d.totals,info.footer]]){
  const host=$(id);host.replaceChildren();
  for(const [k,title] of Object.entries(defs)){
   const label=node('label',title),el=node('input');
   el.id=id+'-'+k;el.maxLength=100;el.autocomplete='off';el.value=data[k]||'';
   if(id==='footerFields')el.inputMode='decimal';
   el.oninput=()=>{data[k]=el.value;changed(j)};
   label.append(el);host.append(label)
  }
 }
}
function showMapping(d,row){
 const body=$('mapTable').tBodies[0];body.replaceChildren();
 let other=0;
 for(const c of d.layout||[]){
  const tr=node('tr'), k=c.key;
  const known=labels[k],alt=known?null:row?.unmapped?.[other++];
  for(const v of [c.label||'—',known||(k==='_duplicate'?'Duplicate · review':'Unmapped'),c.left==null?'—':c.left+'–'+c.right,
   row?.original?.[k]||alt?.text||'—',row?.cloud_original?.[k]||'—',row?.values[k]||'—'])tr.append(node('td',v));
  if(!known)tr.className='warn';
  body.append(tr);
 }
}
$('checkRef').onclick=()=>$('referenceFile').click();
$('closeAudit').onclick=()=>$('audit').close();
$('referenceFile').onchange=async e=>{
 const f=e.target.files[0];e.target.value='';if(!f)return;
 $('refBody').hidden=true;$('fileStatus').textContent='Reading locally…';
 $('audit').showModal();$('checkRef').disabled=true;
 try{
  if(f.size>8*1024**2)throw Error('Choose one invoice CSV under 8 MB.');
  const r=await api('reference',f);
  $('fileStatus').textContent=[r.invoice,r.date,r.items+' items','34 fields per record',r.errors.length?r.errors.length+' issues':'Arithmetic checks passed'].join(' · ');
  amounts($('refNumbers'),r.amounts);issues($('refAlerts'),r.warnings,r.errors);
  const sel=$('whichRecord');
  options(sel,r.records.map((a,i)=>[i,(i+1)+' · '+(a[0]==='T'?a[5]+' / '+a[8]:a[0]==='H'?'Header':'Footer')]),1);
  sel.onchange=()=>{
   const a=r.records[Number(sel.value)],body=$('refTable').tBodies[0];
   body.replaceChildren();
   a.forEach((v,i)=>{
    const tr=node('tr');
    tr.append(node('td',a[0]+(i+1)),node('td',r.labels[a[0]][i]),node('td',v===''?'(blank)':v,v===''?'fine':'literal'));
    body.append(tr)
   });
   body.closest('.grid').scrollTop=0;
  };
  sel.onchange();$('refBody').hidden=false;
 }catch(err){$('fileStatus').textContent=err.message}
 finally{$('checkRef').disabled=false}
};
$('audit').onclose=()=>{$('whichRecord').onchange=null;$('whichRecord').replaceChildren();$('refTable').tBodies[0].replaceChildren()};
async function downloadDraft(route,source){
 try{
  let result;
  const headers={};
  for(let attempt=0;attempt<4;attempt++){
   try{result=await api(route,source,false,headers);break}
   catch(err){
    if(err.needsSchemeTest&&!headers['X-BillFlow-Scheme-Test']){
     if(!confirm('Prepare scheme/free quantity TEST draft?\n\nConfirm that Printed amount is the final taxable amount after all schemes and discounts, before GST. Sch, Sch Amt and ScD may all be populated. They stay unchanged in your review; T23/T24 represent the overall deduction once. Free must be separate from billed Qty; T22 is a provisional free quantity field.\n\nKeep a Review CSV with the original values. Test the import before posting.'))return;
     headers['X-BillFlow-Scheme-Test']='confirm';
     continue;
    }
    if(err.needsDuplicateConfirmation&&!headers['X-BillFlow-Duplicate']){
     if(!confirm(err.message+'\n\nExport this invoice again?'))return;
     headers['X-BillFlow-Duplicate']='confirm';
     continue;
    }
    if(route!=='convert-review'||!(err.needsBillDate||err.needsPurchaseDate))throw err;
    for(const [needed,key,label] of [[err.needsBillDate,'X-BillFlow-Date','printed bill date'],[err.needsPurchaseDate,'X-BillFlow-Purchase','purchase date']]){
     if(!needed)continue;
     if(headers[key])throw err;
     const value=prompt('Enter the '+label+' (DD-MM-YYYY) for this conversion. The saved review stays unchanged.');
     if(value===null)return;
     if(!/^\d{1,2}[-/.]\d{1,2}[-/.]\d{4}$/.test(value.trim()))throw Error('Use DD-MM-YYYY for the '+label+'.');
     headers[key]=value.trim();
    }
   }
  }
  if(!result)throw Error('Unable to prepare the draft. Check invoice details.');
  const message=[(result.schemeTest?'PharmaBytes SCHEME/FREE TEST draft · ':'PharmaBytes CSV draft · ')+result.items+' items · 34 columns',
   'OCR can be wrong. Check product, batch, expiry, quantity, prices, tax and totals against the photo before using this unverified draft.',
   'Purchase date · '+result.purchaseDate+' · Column J uses 01-MM-YYYY for item expiry.',
   supplierCodeMode?'Supplier invoice item codes will be used for T4/T5.':'T4/T5 use the confirmed product-master code.',
   'T15 defaults to zero and T20 to row order unless overridden. F21 uses the first discount.',
   ...result.warnings,'Download this draft?'].join('\n\n');
  if(!confirm(message))return;
  await api('history/record',{supplier:result.supplier,invoice:result.invoice,purchaseDate:result.purchaseDate});
  const name=result.invoice.replace(/[^a-zA-Z0-9_-]/g,'_');
  save(new Blob([result.csv],{type:'text/csv;charset=utf-8'}),(result.schemeTest?'PharmaBytes-SCHEME-TEST-':'PharmaBytes-DRAFT-')+name+'.csv');
  notice('PharmaBytes draft downloaded. '+result.warnings.join(' '));
 }catch(e){notice(e.message);alert(e.message)}
}
$('pharmabytes').onclick=()=>{
 if(!masterCount&&!supplierCodeMode)return notice('Connect a product master or enable supplier invoice codes in Export settings.');
 if(!$('billDate').value.trim()){
  notice('Enter the full printed bill date before PharmaBytes export.');
  $('billDate').focus();
  return;
 }
 if(!$('purchaseDate').value.trim()){
  notice('Enter the purchase date (DD-MM-YYYY) before PharmaBytes export.');
  $('purchaseDate').focus();
  return;
 }
 return downloadDraft('pharmabytes',payload(active.doc))
};
$('convertReview').onclick=()=>$('priorReview').click();
$('priorReview').onchange=e=>{
 const file=e.target.files[0];e.target.value='';
 if(file)return downloadDraft('convert-review',file)
};
init();

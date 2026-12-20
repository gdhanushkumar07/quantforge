'use strict'
const $=id=>document.getElementById(id),val=id=>$(id).value,txt=(id,v)=>$(id).textContent=v,mb=n=>(n/1e6).toFixed(1)+' MB'
const paths={plus:'M12 4v16M4 12h16',chat:'M4 19l-1 3 6-3h8a4 4 0 0 0 4-4V7a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v8Z M8 9h8M8 13h5',box:'M12 2 22 7v10l-10 5-10-5V7Z M2 7l10 5 10-5M12 12v10M7 4.5l10 5',search:'M17 17l5 5M19 10.5a8.5 8.5 0 1 1-17 0 8.5 8.5 0 1 1 17 0',sliders:'M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 0-4 0 2 2 0 1 0 4 0M17 17a2 2 0 1 0-4 0 2 2 0 1 0 4 0',menu:'M3 6h18M3 12h18M3 18h18',panel:'M3 4h18v16H3zM14 4v16',snow:'M12 2v20M3.3 7l17.4 10M3.3 17 20.7 7M9 4l3 3 3-3M9 20l3-3 3 3M4 11l3-2-1-4M18 19l-1-4 3-2M4 13l3 2-1 4M18 5l-1 4 3 2',bars:'M4 20V11M12 20V4M20 20V8',arrow:'M5 12h14m-6-6 6 6-6 6',file:'M5 2h9l5 5v15H5ZM14 2v6h5M9 12h6M9 16h6',clip:'M21 11 11 21a6 6 0 0 1-8-8L14 2a4 4 0 0 1 6 6L9 19a2 2 0 0 1-3-3L16 6',check:'M3 12l6 6L21 5',image:'M2 4h20v16H2ZM2 17l6-6 5 5 4-4 5 5M16 8h.1',up:'M12 20V4M5 11l7-7 7 7',close:'M6 6l12 12M6 18 18 6',spark:'m12 2 3 7 7 3-7 3-3 7-3-7-7-3 7-3Z',cloud:'M6 18a5 5 0 1 1 1-10 6 6 0 0 1 12 2 4 4 0 0 1-1 8Z'}
function icon(el,k){el.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+paths[k]+'"/></svg>'}
document.querySelectorAll('[data-i]').forEach(i=>icon(i,i.dataset.i))
const base=()=>({knowledge:''})
let previous='',generation=0
let config={},token='',draft=base(),plan,job,plans=[],page='build',timer,version=0,art=false,urls=[],seen='',busy=false
const small=()=>matchMedia('(max-width:760px)').matches, workspace=on=>document.body.classList.toggle('compact',!on)
function node(parent,tag,text='',cls=''){const n=document.createElement(tag);n.textContent=text;n.className=cls;parent.append(n);return n}
function fail(e){txt('error',e.message);$('error').hidden=false}
function bind(id,fn){let b=typeof id==='string'?$(id):id;b.onclick=async ev=>{ev.preventDefault();$('error').hidden=true;b.disabled=true;try{await fn(ev)}catch(e){fail(e)}finally{b.disabled=false}}}
function action(el,label,fn,cls='outline'){const b=node(el,'button',label,cls);bind(b,fn);return b}
function tile(parent,title){const d=node(parent,'div','','tile');node(d,'strong',title);return d}
async function api(path,body){
 const file=body instanceof File
 const r=await fetch('/api/v1/'+path,{method:body?'POST':'GET',headers:{'Content-Type':file?'application/octet-stream':'application/json','Idempotency-Key':crypto.randomUUID(),Authorization:'Bearer '+token},body:file?body:JSON.stringify(body)})
 if(!r.ok){let x=await r.json().catch(()=>({}));throw Error(x.detail||x.message||'Request failed. Try again.')}
 return r.headers.get('content-type')?.includes('json')?r.json():r.blob()
}
function end(){requestAnimationFrame(()=>$('feed').scrollTop=$('feed').scrollHeight)}
function clear(){for(const url of urls)URL.revokeObjectURL(url);urls=[];$('messages').replaceChildren();$('welcome').hidden=true}
function line(text,user=false){
 $('welcome').hidden=true
 if(user){end();return node($('messages'),'div',text,'user')}
 const row=node($('messages'),'div','','line');icon(node(row,'i','','bot'),page==='chat'?'box':'spark')
 const content=node(row,'div',text);end();return content
}
function fileLink(parent,data,name,label){
 const url=URL.createObjectURL(data);urls.push(url)
 const a=node(parent,'a',label);a.href=url;a.download=name;return a
}
function tags(){
 const d=$('attachments');d.replaceChildren()
 if(page!=='build')return
 if(draft.knowledge)action(d,'Reference attached ×',()=>{draft.knowledge='';tags()})
}
async function recent(){
 plans=await api('plans')
 const el=$('recent');el.replaceChildren()
 for(const p of plans.filter(p=>p.job||p.status==='PENDING'&&p.spec.expires>Date.now()/1000)){
 const b=action(el,p.spec.name||p.spec.model.split('/')[1],()=>navigate('build/'+p.id),'');b.title=p.spec.model+' · '+p.status
 }
 if(!el.children.length)node(el,'small','Your builds will appear here.')
}
function stages(){
 const el=$('progress');el.replaceChildren()
 const pending=plan?.status==='PENDING',built=job?.status==='SUCCEEDED'
 const phase=job?.phase||''
 const step=!plan?0:pending?1:!job?1:built?4:phase.includes('VERIFY')||phase.includes('FINAL')||phase==='PUBLISH'?3:2
 node(el,'div',plan?(job?.status||plan.status):'Your workflow','eyebrow')
 const list=[['search','Find a model',plan?plan.spec.model.split('/')[1]:'Match your task and device'],['sliders','Review plan',plan?plan.spec.presets.join(' + '):'Choose size and precision'],['box','Quantize',job&&!built?phase:'Fetch and compress weights'],['bars','Check quality',built?'View scores below':'Compare before and after'],['cloud','Host or download',built?plan.session:'Try online or run offline']]
 list.forEach(([ic,label,desc],i)=>{
 const done=i<step||i===4&&built&&['READY','STOPPED','OFF'].includes(plan.session)
 const row=node(el,'div','','stage '+(done?'done':i===step?'current':''))
 icon(node(node(row,'b'),'i'),done?'check':ic);const d=node(row,'div',label);node(d,'small',desc)
 })
}
function side(){
 stages()
 const d=$('details');d.replaceChildren()
 if(!plan)return
 const s=plan.spec
 if(job?.results){summary(d);return}
 if(job){
 const t=tile(d,job.status+' · '+job.phase)
 if(['QUEUED','RUNNING'].includes(job.status))action(t,'Cancel build',async()=>{await api('jobs/'+job.id+'/cancel',{});await refresh(plan.id)})
 else node(t,'p',job.error||'Work has stopped.')
 return}
 const card=tile(d,s.name||'Build plan')
 node(card,'p',s.model)
 node(card,'small',mb(s.source_bytes)+' source download')
 for(const c of s.choices.filter(c=>s.presets.includes(c.preset)))node(card,'p',c.preset+' · ~'+mb(c.estimated_bytes)+' · '+(c.ram_bytes/1e9).toFixed(2)+' GB RAM')
 node(card,'p',s.host?'Smallest passing fit · 15 min hosting · '+s.prompts+' prompts':'Download only')
 node(card,'p',s.cases.length+' checks / minimum '+s.minimum+'%')
 node(card,'p',s.usd===0?'$0 local build':'Estimated $'+(s.aws_estimate.illustrative_micro_usd/1e6).toFixed(3)+' · reserve $'+(s.aws_estimate.reserve_micro_usd/1e6).toFixed(3))
 const detail=node(card,'details');node(detail,'summary','Instructions and checks');node(detail,'p',s.profile)
 for(const c of s.cases||[])node(detail,'p',c.question+' → '+c.expected+(c.avoid?' · exclude '+c.avoid:''))
 if(s.knowledge)node(detail,'p',s.knowledge)
 node(detail,'small','Revision '+s.revision+' · 6 file grants')
 if(plan.status!=='PENDING'){node(card,'p',plan.status);action(card,'Create new plan',()=>navigate('build'));return}
 node(card,'small','Valid until '+new Date(s.expires*1000).toLocaleTimeString())
 const label=node(card,'label'),accept=node(label,'input');accept.type='checkbox';label.append(' I accept the ')
 const lic=node(label,'a','Apache 2.0 license');lic.href='https://www.apache.org/licenses/LICENSE-2.0';lic.target='_blank';lic.rel='noopener'
 const id=plan.id,hash=plan.hash
 const b=action(card,s.reuse?'Approve hosting':'Approve build',async()=>{
 await api('plans/'+id+'/approve',{hash,accept_license:accept.checked})
 line('Approved. I’ll follow the job here. You can return to this build from the sidebar.')
 await recent();await refresh(id);usage().catch(fail)
 },'primary wide')
 b.disabled=true;accept.onchange=()=>b.disabled=!accept.checked
 action(card,'Discard',async()=>{await api('plans/'+id+'/reject',{});await recent();navigate('build')})
}
function speed(m){
 const rows=m.tests?.length?m.tests:m.checks
 const times=rows.map(x=>x.timings).filter(x=>x?.predicted_ms>0&&x.predicted_n>0)
 if(!times.length)return 'unmeasured'
 return (1000*times.reduce((n,t)=>n+t.predicted_n,0)/times.reduce((n,t)=>n+t.predicted_ms,0)).toFixed(1)+' tokens/s'
}
function score(m){return m.score?m.score.passed+'/'+m.score.total+' · '+m.score.percent+'%':m.checks.filter(x=>x.passed).length+'/3'}
async function download(m,extension){
 const data=await api('jobs/'+job.id+'/download-url',{preset:m.preset,extension})
 const a=document.createElement('a');a.href=data.url||URL.createObjectURL(data);a.download=m.preset+'.'+extension;a.click()
 if(!data.url)setTimeout(()=>URL.revokeObjectURL(a.href),60000)
}
function summary(d){
 const s=plan.spec
 const t=tile(d,s.name||'Results')
 node(t,'small',s.model+' · '+(job.execution?.region||config.mode))
 if(plan.reason)node(t,'p',plan.reason,'warn')
 if(plan.session==='READY'||plan.session==='GENERATING'){
 node(t,'p','Hosted · '+(plan.selected||s.presets[0])+' · '+plan.left+' prompts','good')
 node(t,'small','','count')
 if(page!=='chat')action(t,'Chat with your model',()=>navigate('chat/'+plan.id),'primary wide')
 action(t,'Stop hosting',async()=>{await api('deployments/'+plan.id+'/stop',{});await refresh(plan.id)})
 }else if(plan.session==='STARTING')node(t,'p','Loading and verifying model…')
 if(plan.inference)node(t,'small','Verified '+plan.inference.verified_sha256.slice(0,14)+'… · '+plan.inference.load_seconds+'s load')
 for(const m of Object.values(job.results)){
 const box=tile(d,m.preset+' · '+mb(m.bytes))
 node(box,'p',mb(m.baseline.bytes)+' F16 → '+mb(m.bytes)+' '+m.preset)
 node(box,'small',mb(m.saved)+' saved · '+(100*m.saved/m.baseline.bytes).toFixed(1)+'% smaller')
 node(box,'p',m.score?.basis==='requirements'?'Your requirements':'Example checks')
 node(box,'div',score(m.baseline)+' → '+score(m),'stat')
 node(box,'small','F16 → compressed · phrase checks')
 node(box,'p','Decode speed · '+speed(m.baseline)+' → '+speed(m))
 node(box,'small','Load · '+m.baseline.load_seconds+'s → '+m.load_seconds+'s')
 node(box,'p','Measured after '+m.elapsed_seconds+'s from build start · '+m.layout.tensors+' tensors')
 action(box,'Save measurements',()=>{const a=document.createElement('a');const url=URL.createObjectURL(new Blob([JSON.stringify(m,null,2)],{type:'application/json'}));a.href=url;a.download=m.preset+'-report.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)})
 const original=m.baseline.tests||[],current=m.tests||[]
 if(current.length){
 const lost=current.filter((x,i)=>!x.passed&&original[i]?.passed).length
 const fixed=current.filter((x,i)=>x.passed&&!original[i]?.passed).length
 node(box,'p',lost+' regressions · '+fixed+' improvements',lost?'bad':'good')
 }
 const view=node(box,'details');node(view,'summary','Inspect answers')
 const rows=x=>x.tests?.length?x.tests:x.custom?[x.custom]:x.checks
 rows(m).forEach((x,i)=>{
 node(view,'p',x.question)
 if(x.expected)node(view,'small','Required: '+x.expected+(x.avoid?' · forbidden: '+x.avoid:''))
 for(const [label,r] of [['F16',rows(m.baseline)[i]],[m.preset,x]])node(view,'p',label+' · '+(r.passed?'Pass':'Miss')+' — '+r.answer,r.passed?'good':'bad')
 if(!x.passed&&x.expected){
 const base=rows(m.baseline)[i]
 node(view,'small',base.passed?'Lost after compression. Compare a higher precision.':m.knowledge&&!x.source?'No passage matched. Add a reference with the question’s keywords.':'Both versions missed. Check the source, instructions and expected phrase.')
 }
 if(x.source)node(view,'small',x.source)
 })
 node(view,'small','SHA-256 '+m.sha256)
 action(box,'Get GGUF',()=>download(m,'gguf'));action(box,'Offline kit',()=>download(m,'zip'))
 if(['STOPPED','OFF'].includes(plan.session)&&(m.score?.basis!=='requirements'||m.score.percent>=s.minimum))action(box,'Propose hosting',()=>reuse(m))
 }
}
async function reuse(m){
 const {model,profile,context,knowledge,name,minimum,ram,disk}=plan.spec
 const result=await api('plans',{model,profile,context,knowledge,name,minimum,ram,disk,host:true,reuse:job.id,presets:[m.preset]})
 showPlan(result)
}
function feedback(){
 const rows=Object.values(job.results)
 const gated=rows[0].score?.basis==='requirements',target=plan.spec.minimum||100
 const good=rows.filter(m=>m.score?.percent>=target).sort((a,b)=>a.bytes-b.bytes)
 let text=gated?(good.length?'Smallest preset meeting your '+target+'% target: '+good[0].preset+'.':rows[0].baseline.score.percent<target?'The original missed your target too. Check the reference passages, refine the instructions or try a different base model.':'The original passed, but compression lost required answers. Try higher precision.'):'These are three example checks. Add your own to measure your task.'
 const box=line(text+' Open the workspace to compare actual answers and export the files.')
 if(gated&&!good.length){
 const baseFailed=rows[0].baseline.score.percent<target
 action(box,'Review failed checks',()=>command('Use the prior scores to suggest changes. Preserve my original task and tests.'))
 }
 if(plan.session==='READY')action(box,'Chat with your model',()=>navigate('chat/'+plan.id),'primary')
}
function transcript(){
 clear()
 node($('messages'),'h2',plan.spec.name||'Chat with your model')
 node($('messages'),'small',plan.spec.model+' · '+(plan.selected||plan.spec.presets[0])+' · '+plan.session)
 if(!plan.history.length)line('Ask a question using your saved instructions and reference, or select Illustration to design a vector scene.')
 for(const m of plan.history){
 const row=line(m.content,m.role==='user')
 if(m.source){const src=node(row,'details');node(src,'summary','Retrieved passages');node(src,'p',m.source)}
 if(m.art){const a=fileLink(row,new Blob([m.art],{type:'image/svg+xml'}),'illustration.svg','Save SVG');const img=node(row,'img');img.alt=m.content;img.src=a.href}
 }
 if(plan.session==='GENERATING')line('Generating…')
 if(plan.session==='STOPPED')line('Hosting has stopped. Your downloads are still available in the workspace.')
 $('send').disabled=plan.session!=='READY'||!plan.left
 if(plan.session==='STOPPED'&&job?.results){
 const chosen=job.results[plan.selected||plan.spec.presets[0]]
 if(chosen)action($('messages'),'Propose hosting again',()=>reuse(chosen),'outline')
 }
}
async function refresh(id,restore=false){
 clearTimeout(timer);const v=++version
 const p=await api('plans/'+id),j=p.job?await api('jobs/'+p.job):null
 if(v!==version)return
 plan=p;job=j
 if(restore){previous=p.id;draft.knowledge=p.spec.knowledge;tags()}
 side()
 if(page==='chat')transcript()
 else if(job?.results&&seen!==p.id+p.session){if(p.session!=='STARTING'&&p.session!=='GENERATING')feedback();seen=p.id+p.session}
 else if(job&&['FAILED','CANCELLED','TIMED_OUT'].includes(job.status)&&seen!==job.id){line('Build '+job.status.toLowerCase()+' at '+job.phase+'. '+(job.error||''));seen=job.id}
 if(['RUNNING','QUEUED','CANCEL_REQUESTED'].includes(job?.status)||['STARTING','GENERATING'].includes(p.session)){
 const retry=()=>refresh(id).catch(e=>{fail(e);if(plan?.id===id)timer=setTimeout(retry,10000)})
 timer=setTimeout(retry,document.hidden?8000:2200)
 }
}
setInterval(()=>{
 if(plan?.session!=='READY')return
 const left=Math.max(0,plan.until-Math.floor(Date.now()/1000))
 document.querySelectorAll('.count').forEach(el=>el.textContent=Math.floor(left/60)+'m '+left%60+'s left')
 if(!left){plan.session='EXPIRED';refresh(plan.id).catch(fail)}
},1000)
function showPlan(p){
 plan=p;job=null;previous=p.id;seen=''
 history.replaceState(null,'','#build/'+p.id)
 const box=line(p.spec.model+' / '+p.spec.presets.join(' + ')+' / '+(p.spec.host?'Host after passing':'Download only'))
 for(const c of p.spec.cases)node(box,'p',c.question+' -> '+c.expected)
 node(box,'strong','Plan ready for review. No job has started.')
 action(box,'Review and approve',()=>{workspace(true);$('work').scrollTop=$('work').scrollHeight},'primary')
 end()
 workspace(!small());$('work').scrollTop=0;side();recent().catch(fail)
}
async function requestPlan(p,choice){
 if(busy)return
 if(previous!==p.id)throw Error('Use the most recent recommendation or ask again in chat.')
 busy=true
 try{
 const text=choice?p.ranking[choice-1].model:'Prepare a plan using the requirements in this chat.'
 line(text,true)
 await propose(text,choice?{choice}:{prepare:true})
 }finally{busy=false}
}
function prepareButton(box,p){
 action(box,'Prepare plan',()=>requestPlan(p),'primary')
 node(box,'small','Checks the model and prepares a proposal. Approval starts the build.')
}
async function propose(message,options={}){

 const current=++generation
 const waiting=line(options.choice?'Checking the Hugging Face revision...':options.prepare?'Preparing checks and verifying the model...':'Waiting for Gemini...')
 let p
 try{p=await api('agent/chat',{message,previous,knowledge:draft.knowledge,...options})}
 finally{waiting.parentElement.remove()}
 if(current!==generation)return
 if(p.remaining!=null)txt('quota',p.remaining+' requests left today')
 if(p.spec)return showPlan(p)
 previous=p.id
 if(!p.plan_id){plan=job=null;clearTimeout(timer);version++;history.replaceState(null,'','#build');side()}
 const box=line(p.notice?'':p.reply)
 if(p.notice)node(box,'small',p.notice)
 if(p.action==='budget'){await usage();node(box,'small',$('cost').textContent)}
 if(p.action==='models')action(box,'My models',()=>navigate('models'))
 if(['workspace','download','host'].includes(p.action))workspace(true)
 if(!p.show_results){
 if(plan?.status==='PENDING')action(box,'Review and approve',()=>workspace(true),'primary')
 else if(!p.plan_id&&(p.notice||p.dialog?.length>=4)){
 if(p.ranking?.length)action(box,'Review first match',()=>requestPlan(p,1),'primary')
 else prepareButton(box,p)
 }
 end()
 return
 }
 const b=p.brief
 node(box,'small',b.presets.join(' + ')+' / '+(b.host?'Host after checks':'Download only')+'. Tell me if you want to change this.')
 for(const c of b.tests)node(box,'p',c.question+' -> '+c.expected)
 node(box,'strong','Choose a model or reply with its number.')
 p.ranking.forEach((m,i)=>{
 const card=tile(box,(i+1)+'. '+m.model)
 node(card,'small',m.reason+' / '+Math.round(m.params/1e6)+'M parameters / '+(m.downloads||0).toLocaleString()+' downloads')
 if(m.estimated_bytes)node(card,'small','Estimated compressed size '+mb(m.estimated_bytes))
 const link=node(card,'a','Hugging Face');link.href='https://huggingface.co/'+m.model;link.target='_blank';link.rel='noopener'
 action(card,'Choose model',()=>requestPlan(p,i+1))
 })
 end()
}
async function command(text){
 line(text,true)
 await propose(text)
}
function view(key){
 page=key;art=false;$('art').classList.remove('active')
 $('navModels').classList.toggle('active',key!=='build');$('navBuild').classList.toggle('active',key==='build')
 txt('heading',key==='build'?'Builder chat':key==='models'?'My models':'Chat with your model')
 $('bottom').hidden=false;$('composer').hidden=key==='models'
 $('attach').hidden=key!=='build'
 $('agentBar').hidden=key!=='build';$('art').hidden=key!=='chat'
 $('prompt').value='';$('prompt').maxLength=key==='chat'?300:2000
 $('prompt').placeholder=key==='chat'?'Message your quantized model…':'Ask QuantForge to find or build a model…'
 txt('note',key==='build'?'Builder messages go to Gemini. Only approved plans start builds.':key==='chat'?'Powered by your verified GGUF. Check important answers.':'Choose a model to open its conversation or review its build.')
 $('send').disabled=key==='chat';$('rail').classList.remove('open');tags()
}
async function library(){
 await recent();clear()
 node($('messages'),'h2','Chat with your quantized models')
 const finished=plans.filter(p=>p.job)
 if(!finished.length){const box=line('No approved builds yet. Start a chat to create your first model.');action(box,'Start building',()=>navigate('build'))}
 for(const p of finished){
 const t=tile($('messages'),p.spec.name||p.spec.model)
 const status=p.until&&p.until*1000<Date.now()?'STOPPED':p.session
 node(t,'small',p.spec.model+' · '+(p.selected||p.spec.presets.join(' + '))+' · '+status)
 if(status!=='OFF'&&status!=='BLOCKED')action(t,'Open chat',()=>navigate('chat/'+p.id),'primary')
 action(t,'Build & downloads',()=>navigate('build/'+p.id))
 }
 $('feed').scrollTop=0
}
function navigate(hash){if(location.hash==='#'+hash)return router();location.hash=hash}
async function router(){
 previous='';generation++;txt('quota',''); clearTimeout(timer);version++;plan=job=null;draft=base();clear();seen='';$('error').hidden=true
 const [key,id]=location.hash.slice(1).split('/')
 view(['models','chat'].includes(key)?key:'build')
 workspace(!small());side()
 if(page==='models'){workspace(false);return library()}
 if(id){
 await refresh(id,true)
 if(page==='build'){line(plan.spec.name+' / '+plan.reply);if(plan.status==='PENDING')action(line('This plan is waiting for approval.'),'Review plan',()=>workspace(true))}
 }else{$('welcome').hidden=false;view('build')}
}
window.onhashchange=()=>router().catch(fail)
$('composer').onsubmit=async e=>{
 e.preventDefault()
 const text=val('prompt').trim();if(!text||busy)return
 busy=true;$('send').disabled=true;$('error').hidden=true;$('prompt').value=''
 try{
 if(page==='chat'){
 await api('deployments/'+plan.id+'/messages',{message:text,poster:art});await refresh(plan.id)
 }else await command(text)
 }catch(e){fail(e);$('prompt').value=text}
 finally{busy=false;$('send').disabled=page==='chat'&&(plan?.session!=='READY'||!plan.left)}
}
$('prompt').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!$('send').disabled)$('composer').requestSubmit()}}
bind('fresh',()=>navigate('build'))
function startWith(text){$('prompt').value=text;$('prompt').focus()}
bind('sample',()=>startWith('I want a model that '))
bind('compare',()=>startWith('Compare Q4 and Q8 for a model that '))
bind('menu',()=>$('rail').classList.toggle('open'))
bind('toggle',()=>document.body.classList.toggle('compact'));bind('hide',()=>workspace(false))
document.addEventListener('click',e=>{if(!e.target.closest('#rail,#menu'))$('rail').classList.remove('open')})
bind('attach',()=>$('upload').click());bind('docs',()=>$('upload').click())
$('upload').onchange=async()=>{
 const f=$('upload').files[0];if(!f)return
 try{
 if(f.size>2000000)throw Error('Choose a text PDF, TXT or Markdown file under 2 MB.')
 const result=await api('documents',f);draft.knowledge=result.text
 tags();line('Reference attached. Tell me what to test and give one example answer. Gemini cannot see your document.')
 }catch(e){fail(e)}finally{$('upload').value=''}
}
bind('art',()=>{art=!art;$('art').classList.toggle('active',art);$('prompt').placeholder=art?'Describe a forest, village, ocean or mountain illustration…':'Message your quantized model…';txt('note',art?'Model-selected SVG scenes · one preview turn per illustration':'Powered by your verified GGUF. Check important answers.')})
async function usage(){
 const me=await api('me')
 txt('who',me.mode==='AWS'?'AWS workspace':'Local workspace')
 txt('cost',me.killed?'Emergency stop':me.mode==='AWS'?'$'+(me.remaining_micro/1e6).toFixed(2)+' app allowance':'$0 AWS spend · CPU')
 return me
}
async function init(){
 config=await api('health');txt('mode',config.mode)
 if(config.mode==='AWS'&&!token){$('login').hidden=false;$('credentials').close();line('Sign in to your invited AWS workspace.');action($('messages'),'Sign in',()=>$('login').click());return}
 const me=await usage();await router();await recent()
 const p=me.last_chat
 if(page==='build'&&!plan&&p&&p.dialog.length>=4&&(!me.latest||me.latest.spec.expires-900<p.expires-1800)){
 const restore=async()=>{
 history.replaceState(null,'','#build');await router()
 previous=p.id
 for(const row of p.dialog)line(row.user??row.assistant,!!row.user)
 const box=line('Conversation restored. No build started in this chat.')
 if(p.ranking?.length)action(box,'Review first match',()=>requestPlan(p,1),'primary')
 else prepareButton(box,p)
 end()
 }
 const resume=action($('recent'),'Resume last chat',restore,'outline')
 $('recent').prepend(resume)
 await restore()
 }
}
bind('login',async()=>{
 if(token){
 try{await fetch('https://cognito-idp.'+config.region+'.amazonaws.com/',{method:'POST',headers:{'Content-Type':'application/x-amz-json-1.1','X-Amz-Target':'AWSCognitoIdentityProviderService.GlobalSignOut'},body:JSON.stringify({AccessToken:token})})}
 finally{token='';location.reload()}
 return}
 const call=async(name,body)=>{
 const r=await fetch('https://cognito-idp.'+config.region+'.amazonaws.com/',{method:'POST',headers:{'Content-Type':'application/x-amz-json-1.1','X-Amz-Target':'AWSCognitoIdentityProviderService.'+name},body:JSON.stringify({ClientId:config.client,...body})})
 if(!r.ok){
 const err=await r.json().catch(()=>({}))
 throw Error(err.__type?.includes('InvalidPassword')?'Choose a different password with uppercase, lowercase, numbers and a symbol.':'Sign-in failed. Check your username and password. On first login use the temporary password, then choose a new one.')
 }return r.json()}
  const credentials=async(change=false)=>{
 const d=$('credentials')
 txt('challenge',change?'Set a new password':'Sign in')
 $('username').readOnly=change
 $('password').autocomplete=change?'new-password':'current-password'
 d.returnValue=''
 d.showModal()
 await new Promise(resolve=>d.onclose=resolve)
 const value=val('password')
 $('password').value=''
 if(d.returnValue!=='continue')throw Error('Sign-in cancelled')
 return value
 }
 const PASSWORD=await credentials(),USERNAME=val('username')
 let r=await call('InitiateAuth',{AuthFlow:'USER_PASSWORD_AUTH',AuthParameters:{USERNAME,PASSWORD}})
 if(r.ChallengeName==='NEW_PASSWORD_REQUIRED')r=await call('RespondToAuthChallenge',{ChallengeName:r.ChallengeName,Session:r.Session,ChallengeResponses:{USERNAME,NEW_PASSWORD:await credentials(true)}})
 token=r.AuthenticationResult.AccessToken;txt('login','Sign out');await init()
})
init().catch(fail)

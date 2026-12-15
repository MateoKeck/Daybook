'use strict';
const $ = selector => document.querySelector(selector);
function esc(s=''){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
const paths={
 mic:'<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 11a7 7 0 0 0 14 0m-7 7v4m-3 0h6"/>',
 today:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
 calendar:'<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v5m10-5v5M3 11h18"/>',
 tasks:'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="m7 12 3 3 7-7"/>',
 assistant:'<path d="m12 3 2.4 6.6L21 12l-6.6 2.4L12 21l-2.4-6.6L3 12l6.6-2.4zM20 2v4m-2-2h4"/>',
 approvals:'<path d="m3 14 3-9h12l3 9v5H3zM3 14h5l2 3h4l2-3h5"/>',
 connections:'<path d="m10 7 2-2a4 4 0 0 1 6 6l-3 3m-1 3-2 2a4 4 0 0 1-6-6l3-3m0 5 6-6"/>',
 search:'<circle cx="10" cy="10" r="6.5"/><path d="m15 15 5 5"/>',
 bell:'<path d="M4 17c3-3 2-5 3-9a5.3 5.3 0 0 1 10 0c1 4 0 6 3 9H4zm6 3c1 2 3 2 4 0"/>',
 plus:'<path d="M12 5v14M5 12h14"/>', check:'<path d="m4 12 5 5L20 6"/>',
 todaylight:'<path d="M3 17h18M5 20h14M7 14a5 5 0 0 1 10 0M12 3v3M3 8l3 2m15-2-3 2"/>',
 send:'<path d="m4 12 15-7-4 15-3-6-8-2zm8 2 7-9"/>', sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2m0-14-2 2M7 17l-2 2"/>',
 clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>', left:'<path d="m14 5-7 7 7 7"/>',right:'<path d="m9 5 7 7-7 7"/>'
};
function icon(name){return '<svg class="i" viewBox="0 0 24 24" aria-hidden="true">'+(paths[name]||paths.today)+'</svg>';}
const uid=()=>crypto.randomUUID();
const localDate=(d=new Date())=>[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
const today=()=>localDate();
const labels={today:'Today',calendar:'Calendar',tasks:'Tasks',assistant:'Assistant',approvals:'Approvals',connections:'Apps & agents'};
function seed(){
 const date=today(), events=[['Morning planning','09:00','09:30','Work'],['Team check-in','10:30','11:00','Work'],['Lunch walk','12:15','12:45','Personal'],['Focus time','14:00','15:30','Work']];
 return {sample:true,events:events.map(([title,time,endTime,scope])=>({id:uid(),title,date,time,endTime,scope,sample:true})),tasks:[['Review weekly priorities','Work'],['Plan meals for the week','Personal'],['Send meeting notes','Work'],['Book a workout class','Personal']].map(([title,scope])=>({id:uid(),date,title,scope,sample:true,done:false})),agents:[],proposals:[]};
}
const storeKey='daybook.workspace.v1';
let state;try{state=JSON.parse(localStorage.getItem(storeKey))}catch{}
if(!state||!Array.isArray(state.tasks)||!Array.isArray(state.events))state=seed();
let view='today',request=0,toastTimer;
function toast(text){$('#toast').textContent=text;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').textContent='',5700);}
function save(){try{localStorage.setItem(storeKey,JSON.stringify(state));}catch{toast('Browser storage is full. Changes may be lost when this tab closes.');}window.DaybookServices?.save(DB);}
function modal(title,body){const m=$('#modal');m.innerHTML='<div class="cardhead"><h2>'+esc(title)+'</h2><button class="iconbtn" data-act="close" aria-label="Close">×</button></div>'+body;if(!m.open)m.showModal();}
function close(){ $('#modal').close(); }
function fmtTime(t){if(!t)return 'All day';let [h,m]=t.split(':').map(Number);return (h%12||12)+':'+String(m).padStart(2,'0')+(h>=12?' PM':' AM');}
function eventsOn(date){return [...state.events,...DB.remoteEvents].filter(e=>e.date===date||(e.date<date&&e.lastDate>=date)).sort((a,b)=>(a.time||'').localeCompare(b.time||''));}
function tag(scope){return '<span class="tag '+(scope==='Personal'?'personal':'')+'">'+esc(scope||'Personal')+'</span>';}
function eventRows(events){return events.map(e=>'<button class="row eventbutton" data-act="event-edit" data-id="'+esc(e.id)+'" data-provider="'+esc(e.provider||'local')+'"><span class="when">'+esc(fmtTime(e.time))+'</span><span class="eventbar '+(e.scope==='Personal'?'personalbar':'')+'"></span><span class="details"><b>'+esc(e.title)+'</b><small>'+esc(e.allDay?'All day':fmtTime(e.time)+' – '+fmtTime(e.endTime))+'</small></span>'+tag(e.scope)+'</button>').join('');}
function taskRows(tasks){return tasks.map(t=>'<div class="row"><button aria-label="'+esc((t.done?'Reopen ':'Complete ')+t.title)+'" aria-pressed="'+!!t.done+'" class="check '+(t.done?'done':'')+'" data-act="toggle" data-id="'+esc(t.id)+'">'+(t.done?icon('check'):'')+'</button><button class="details taskname" data-act="task-edit" data-id="'+esc(t.id)+'"><b class="'+(t.done?'strike':'')+'">'+esc(t.title)+'</b><small>'+esc(t.time?fmtTime(t.time):t.date===today()?'Today':t.date||'Anytime')+'</small></button>'+tag(t.scope)+'</div>').join('');}
function card(title,ic,link,body){return '<article class="card"><header class="cardhead"><div class="section-title">'+icon(ic)+'<h2>'+title+'</h2></div><button class="link" data-nav="'+link+'">View all</button></header><div class="cardbody">'+body+'</div></article>';}
function weatherHTML(){let w=DB.weatherInfo||{label:'San Francisco',condition:'Loading forecast…'};return '<span class="weathericon">'+icon('sun')+'</span><div><b>'+esc(w.label)+'</b> <span>'+esc(w.ready?w.temp+'°F · '+w.condition:w.condition)+'</span><br><small>'+esc(w.ready?'High '+w.high+'° · Low '+w.low+'° · ':'')+'<a style="color:inherit" href="https://open-meteo.com/" target="_blank" rel="noreferrer">Open-Meteo</a></small></div><button class="link loc" data-act="weather">Use my location</button>';}
function renderToday(){
 const now=new Date(), date=today(), events=eventsOn(date);
 const tasks=state.tasks.filter(t=>!t.done && t.date && t.date<=date)
   .sort((a,b)=>a.date.localeCompare(b.date) || (a.time||'24:00').localeCompare(b.time||'24:00'));
 const next=events.find(e=>e.date===date && e.time && e.time>=now.toTimeString().slice(0,5));
 const greeting=now.getHours()<12?'Good morning':now.getHours()<18?'Good afternoon':'Good evening';
 const row=e=>'<button class="next-meeting" data-act="meeting" data-id="'+esc(e.id)+'" data-provider="'+esc(e.provider||'local')+'"><span><b>'+esc(e.title)+'</b><small>'+esc(fmtTime(e.time))+' – '+esc(fmtTime(e.endTime))+' · '+esc(e.scope||'Personal')+'</small></span>'+icon('right')+'</button>';
 $('#content').innerHTML='<div class="today-home"><header class="home-heading"><div><p class="home-date">'+esc(now.toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric'}))+'</p><h1>'+greeting+'.</h1></div><button class="home-add" data-act="add" aria-label="Add new">'+icon('plus')+'</button></header>'+
   '<div class="home-weather" id="weather">'+weatherHTML()+'</div>'+
   (state.sample?'<div class="home-samples">Sample day <button data-act="fresh">Remove samples</button></div>':'')+
   '<div class="home-glance"><section><header><h2>Up next</h2><button data-nav="calendar">Calendar</button></header>'+
   (next?row(next):'<p class="home-empty">No more timed events today.</p>')+'</section>'+
   '<section><header><h2>Today’s priority</h2><button data-nav="tasks">Tasks</button></header>'+
   (tasks.length?taskRows(tasks.slice(0,1)):'<p class="home-empty">You’re caught up on tasks due today.</p>')+'</section></div>'+
   '<section class="home-voice" aria-label="Assistant"><button data-act="home-talk" class="talk"><span class="voice-ring">'+icon('mic')+'</span><strong>Talk to Daybook</strong></button><button class="type-request" data-nav="assistant">Type a request</button></section></div>';
}
function navigate(v){if(v==='today' && DB.status.backend)void refresh(today());if(!labels[v])v='today';document.body.classList.remove('menuopen');if(location.hash.slice(1)!==v)location.hash=v;else render();}
function render(){
 view=labels[location.hash.slice(1)]?location.hash.slice(1):'today';document.title='Daybook · '+labels[view];
 document.body.classList.toggle('home-screen',view==='today');
 document.querySelector('meta[name="theme-color"]').content=view==='today'?'#0b1016':'#f8f9f5';
 const nav=k=>'<button class="navitem '+(view===k?'active':'')+'" '+(view===k?'aria-current="page"':'')+' data-nav="'+k+'">'+icon(k)+labels[k]+'</button>';
 $('#nav').innerHTML=['today','calendar','tasks'].map(nav).join('')+'<div class="micro">Assistant</div>'+['assistant','approvals','connections'].map(nav).join('');
 $('#railfoot').innerHTML='<div class="profile"><span class="avatar">'+icon('todaylight')+'</span><span><b>My workspace</b><br><small>Personal & work</small></span></div>';
 $('#crumb').innerHTML=view==='today'?'<strong class="daybook-wordmark">Daybook</strong>':'Workspace <span>/</span> <strong>'+labels[view]+'</strong>';$('.search').innerHTML=icon('search')+'<span>Search</span><kbd>⌘ K</kbd>';$('#bell').innerHTML=icon('bell');
 if(view==='today')renderToday();else if(['tasks','calendar'].includes(view))DaybookViews.render(view);else DaybookExtra.render(view);
}
async function refresh(date=today()){
 const seq=++request;
 try{let a=await fetch('/api/status',{cache:'no-store'});if(!a.ok)return;DB.status=await a.json();DB.status.backend=Array.isArray(DB.status.connections);if(['assistant','connections','approvals'].includes(view)&&!document.querySelector('dialog[open]')&&!document.activeElement?.matches('textarea,input'))render();if(!DB.status.connections?.some(c=>c.connected))return;
 let start=new Date(date+'T12:00:00'),end=new Date(start);start.setDate(start.getDate()-7);end.setDate(end.getDate()+8);
 let r=await fetch('/api/events?'+new URLSearchParams({start:localDate(start),end:localDate(end),timezone:Intl.DateTimeFormat().resolvedOptions().timeZone}));if(!r.ok)throw Error();let info=await r.json();if(seq!==request)return;
 DB.remoteEvents=info.events.map(e=>{let a=new Date(e.start),b=new Date(e.end),t=d=>String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');return {...e,provider:e.calendar||e.provider,date:e.allDay?e.start.slice(0,10):localDate(a),lastDate:localDate(new Date((e.allDay?new Date(e.end.slice(0,10)+'T00:00:00'):b).getTime()-1)),time:e.allDay?'':t(a),endTime:e.allDay?'':t(b),scope:/work/i.test(e.scope)?'Work':'Personal'};});if(info.errors?.length)toast('Some calendars could not refresh. Check Apps & agents.');if(view==='today'||view==='calendar')render();
 }catch{/* A static deployment has no calendar server. */}}
const DB=window.DB={state,save,render,navigate,reloadWorkspace:()=>DaybookServices.reloadWorkspace(DB),today,uid,toast,modal,close,taskRows,eventRows,eventsOn,refresh,remoteEvents:[],status:{connections:[]},updateWeather(){if($('#weather'))$('#weather').innerHTML=weatherHTML();}};
function search(){modal('Search workspace','<label>Search tasks and events<input id="q" autofocus type="search" placeholder="Search by title"></label><div id="results"></div>');function update(){let q=$('#q').value.trim().toLowerCase(),ts=state.tasks.filter(t=>t.title.toLowerCase().includes(q)).slice(0,7),es=[...state.events,...DB.remoteEvents].filter(e=>e.title.toLowerCase().includes(q)).slice(0,7);$('#results').innerHTML=taskRows(ts)+eventRows(es)||'<p class="empty">No matches.</p>';}$('#q').oninput=update;update();}
document.addEventListener('click',e=>{
 const b=e.target.closest('[data-nav],[data-act]');if(!b)return;if(b.dataset.nav){navigate(b.dataset.nav);return;}let act=b.dataset.act,id=b.dataset.id,task=state.tasks.find(t=>t.id===id);
 if(act==='home-talk')DaybookExtra.talk();
 if(act==='meeting'){
   const event=eventsOn(today()).find(item=>item.id===id && (item.provider||'local')===b.dataset.provider);
   if(event)DaybookExtra.openMeeting(event);
 }
 if(act==='menu')document.body.classList.toggle('menuopen');
 if(act==='search')search();if(act==='close')close();
 if(act==='add')modal('Add new','<button class="row" data-act="task-new">'+icon('tasks')+' Task or reminder</button><button class="row" data-act="event-new">'+icon('calendar')+' Calendar event</button>');
 if(act==='task-new'||act==='task-edit'){close();DaybookViews.taskForm(task);}
 if(act==='event-new'||act==='event-edit'){close();let event=[...state.events,...DB.remoteEvents].find(i=>i.id===id&&(!b.dataset.provider||(i.provider||'local')===b.dataset.provider));if(view==='calendar' && event && act==='event-edit')DaybookExtra.openMeeting(event);else DaybookExtra.eventForm(event);}
 if(act==='toggle'&&task){task.done=!task.done;task.sample=false;save();render();if($('#q'))$('#q').oninput();}
 if(act==='weather')DaybookServices.weather(DB,true);
 if(act==='fresh'){state.events=state.events.filter(i=>!i.sample);state.tasks=state.tasks.filter(i=>!i.sample);state.sample=false;save();render();}
});
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();search();}if(e.key==='Escape')document.body.classList.remove('menuopen');});
window.addEventListener('hashchange',render);render();DaybookServices.init(DB);refresh();DaybookViews.startReminders();

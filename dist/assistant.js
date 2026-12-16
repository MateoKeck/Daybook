/* The assistant stores local work in this browser. Provider changes pass through
   the same scoped review flow whether they originate in chat or the calendar. */
window.DaybookExtra = (() => {
  const el = () => document.getElementById('content');
  const html = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const db = () => window.DB;
  const state = () => db().state;
  const saved = () => db().save();
  const notify = message => db().toast(message);
  const day = () => db().today();
  const uid = () => db().uid();
  const list = name => state()[name] || (state()[name] = []);
  const connected = () => (db().status?.connections || []).filter(c => c.connected);
  const history = () => list('assistantHistory');
  const queue = () => list('assistantDrafts');
  let current = '', pendingText = '', transient = '', remoteRows = [], generation = 0, sending = false;
  function nav(view) {
    if (db().navigate) db().navigate(view);
    else render(view);
  }
  async function api(path, method = 'GET', body) {
    const response = await fetch('/api/' + path, {method, headers:body ? {'Content-Type':'application/json'} : {}, body:body ? JSON.stringify(body) : undefined});
    let data;
    try { data = await response.json(); } catch { throw Error('Start the Daybook local server to use connected accounts.'); }
    if (!response.ok) throw Error(data.error || 'The local server could not finish that request.');
    return data;
  }
  const head = (title, hint) => '<header class="dbx-head"><h1>'+html(title)+'</h1><p>'+html(hint)+'</p></header>';
  const btn = (label, action, style='', extra='') => '<button type="button" class="dbx-btn '+style+'" data-x="'+action+'" '+extra+'>'+html(label)+'</button>';
  const field = (label, input) => '<label class="dbx-field">'+label+input+'</label>';
  const inp = (name, value='', type='text', extra='') => '<input name="'+name+'" type="'+type+'" value="'+html(value)+'" '+extra+'>';
  const opt = (value,label,selected) => '<option value="'+html(value)+'" '+(selected?'selected':'')+'>'+html(label)+'</option>';
  const icon = (symbol) => '<span class="dbx-glyph" aria-hidden="true">'+symbol+'</span>';
  function reply(text,extra={}) {history().push({...extra,role:'assistant',text,time:new Date().toISOString(),afterServerMessages:session?.messages.length||0});saved();}
  const agentEnabled = () => !!db().status?.assistant?.enabled;
  const hasTools = () => !!db().status?.backend || agentEnabled();
  const follow=window.DaybookFollow.interfaceFor({html,btn,field,inp,modal,info,api,connected:hasTools,
    local:()=>list('followDrafts'),save:saved,toast:notify,refresh:async()=>{
      if(hasTools()){
        actionRevision++;
        if(readPromise)await readPromise;
        await readSession(true);
      }
      redrawChat();
    }});
  const inAssistant = () => location.hash === '#assistant' && (!!meeting || !!el()?.querySelector('#dbx-compose'));
  let session = null, readPromise = null, agentBusy = false, agentError = '', needsRefresh = false;
  let composerText = '', dictation = null;
  let refreshTimer, actionRevision = 0, readRevision = 0, refreshQueued = false;
  const handoffLabels = {email:'Compose email',reservation:'Find a reservation',file:'Edit a text file'};
  function redrawChat(){
    if(!inAssistant())return;
    el().innerHTML=assistant();bind();
    const log=el().querySelector('.dbx-messages');
    if(log) log.scrollTop=log.scrollHeight;
  }
  function acceptSession(result){
    if(result?.session_id!=='main' || !Array.isArray(result.messages))throw Error('Daybook received an incomplete conversation. Refresh its status before continuing.');
    session=result;agentError='';needsRefresh=false;
  }
  function refreshVisibleConversation(){
    clearTimeout(refreshTimer);
    if(!document.hidden && !meeting && inAssistant() && hasTools())void readSession(true);
  }
  function scheduleBusyRefresh(){
    clearTimeout(refreshTimer);
    if(meeting || agentBusy || readPromise || document.hidden || !inAssistant())return;
    if(refreshQueued)void readSession(true);
    else if(!needsRefresh && (session?.status==='busy' || session?.follow_items?.length))
      refreshTimer=setTimeout(refreshVisibleConversation, session.status==='busy' ? 5000 : 15000);
  }
  document.addEventListener('visibilitychange',refreshVisibleConversation);
  window.addEventListener('online',refreshVisibleConversation);
  window.addEventListener('pageshow',event=>{if(event.persisted)refreshVisibleConversation();});
  async function readSession(force=false){
    if(readPromise || agentBusy){
      if(force && (agentBusy || readRevision!==actionRevision))refreshQueued=true;
      return readPromise;
    }
    if(!force && (session||needsRefresh))return;
    refreshQueued=false;
    const revision=actionRevision;
    readRevision=revision;
    let changed=false;
    readPromise=(async()=>{
      try{
        const result=await api('agent?session_id=main');
        if(revision!==actionRevision)return;
        changed=needsRefresh || JSON.stringify(result)!==JSON.stringify(session);
        acceptSession(result);
      }catch(error){
        if(revision!==actionRevision)return;
        changed=!needsRefresh || agentError!==error.message;
        agentError=error.message;needsRefresh=true;
      }
    })();
    try{await readPromise;}finally{
      readPromise=null;
      if(changed && inAssistant()){
        const input=el().querySelector('#dbx-compose textarea');
        const selection=input && document.activeElement===input ? [input.selectionStart,input.selectionEnd] : null;
        redrawChat();
        if(selection && el().querySelector('#dbx-compose textarea')){
          const replacement=el().querySelector('#dbx-compose textarea');
          replacement.focus({preventScroll:true});
          replacement.setSelectionRange(...selection);
        }
      }
      scheduleBusyRefresh();
    }
  }
  function richText(text){
    // The model supplies untrusted plain text. Only HTTP(S) links are interactive.
    return String(text||'').split(/(https?:\/\/[^\s<>"\]]+)/gi).map(part=>{
      if(!/^https?:\/\//i.test(part))return html(part);
      const url=part.replace(/[).,;]+$/,'');return '<a href="'+html(url)+'" target="_blank" rel="noopener noreferrer">'+html(url)+'</a>'+html(part.slice(url.length));
    }).join('');
  }
  function compoundShoppingRequest(text) {
    return /^(?:search amazon for |(?:find|buy|order) .+? (?:on|from) amazon\b)/i.test(text) && /(?:\bthen\b|[;\n]|\band\s+(?:(?:also|please)\s+)*(?:check|tell|read|turn|switch|set|ask|send|email|text|remind|schedule|book|open|add|find|search|buy|order|show|look)\b)/i.test(text);
  }
  function amazonQuery(text) {
    if (compoundShoppingRequest(text)) return '';
    const match=text.match(/^(?:search amazon for (.+)|(?:find|buy|order) (.+?) (?:on|from) amazon)[.!?]?$/i);
    const query=(match?.[1]||match?.[2]||'').trim().replace(/[.!?]+$/, '').trim();
    return query.length<=300 && !/[\x00-\x1f\x7f]/.test(query) ? query : '';
  }
  function amazonProductId(query) {
    const asin=query.match(/^ASIN\s+([A-Z0-9]{10})$/i);
    if (asin) return asin[1].toUpperCase();
    try {
      const url=new URL(query);
      if (url.origin!=='https://www.amazon.com' && url.origin!=='https://amazon.com') return null;
      if (url.username || url.password) return null;
      const match=url.pathname.match(/^\/(?:[^/]+\/)?(?:dp|gp\/product)\/([a-z0-9]{10})(?:\/|$)/i);
      return match ? match[1].toUpperCase() : null;
    } catch { return null; }
  }
  function newsLinks(message) {
    if(!Array.isArray(message.news_stories))return '';
    return message.news_stories.slice(0,12).map(row=>{
      try{
        const u=new URL(row.url);
        if(u.protocol!=='https:' || !['www.theguardian.com','theguardian.com'].includes(u.host) || u.username || u.password)return '';
        return '<p><a href="'+html(u.href)+'" target="_blank" rel="noopener noreferrer">'+html(row.title)+'</a> · The Guardian · '+html(row.published.slice(0,10))+'</p>';
      }catch{return '';}
    }).join('');
  }
  function amazonCards(message) {
    if (!Array.isArray(message.amazon_searches)) return '';
    return message.amazon_searches.filter(q=>typeof q==='string' && q.trim() && q.length<=300).map(q=>{
      const asin=amazonProductId(q);
      if (!asin && /^https?:\/\//i.test(q)) {
        return '<section class="dbx-permit"><h3>Review product link</h3><p>Use a full Amazon US product link, an ASIN, or an item description to prepare this request.</p></section>';
      }
      const url=new URL(asin ? 'https://www.amazon.com/dp/'+asin : 'https://www.amazon.com/s');
      if (!asin) url.searchParams.set('k', q);
      return '<section class="dbx-permit"><h3>Shop on Amazon</h3><p>'+html(asin ? 'Product ID '+asin : q)+'</p><p>Check the item, total and delivery details before you place your order on Amazon.</p><a class="dbx-btn" target="_blank" rel="noopener noreferrer" href="'+html(url.href)+'">'+(asin ? 'Review this item' : 'See matching items')+'</a></section>';
    }).join('');
  }
  function restaurantSearches(message){
    return (message.restaurant_searches || []).map(search=>{
      const url = window.DaybookHandoff.restaurantSearchUrl(search);
      const details = search.query+' in '+search.city+' · '+search.date+' at '+search.time+' · Party of '+search.party_size;
      return '<p>'+html(details)+'</p><a class="dbx-btn" href="'+html(url)+'" target="_blank" rel="noopener noreferrer">Check tables on OpenTable</a>';
    }).join('');
  }
  const assistantApps = new Map([
    ['Claude', 'https://claude.ai/new'], ['ChatGPT', 'https://chatgpt.com/'], ['Muse', 'https://applink.muse.ai/']
  ]);
  function assistantHandoffs(message) {
    return (message.assistant_handoffs || []).filter(h => h && assistantApps.has(h.assistant) && typeof h.prompt === 'string').map(h =>
      '<section class="dbx-permit"><h3>Request for '+html(h.assistant)+'</h3><pre class="dbx-handoff-text">'+html(h.prompt)+'</pre>'+
      '<div class="dbx-controls">'+btn('Copy request','copy-assistant-request')+
      '<a class="dbx-btn" target="_blank" rel="noopener noreferrer" href="'+assistantApps.get(h.assistant)+'">Open '+html(h.assistant)+'</a></div></section>'
    ).join('');
  }
  function addressedRequest(text) {
    const match=text.match(/^(ask|prepare for)\s+(Claude|ChatGPT|Muse)\b(?:\s*[:,]\s*|\s+(?:to\s+)?)([\s\S]+)$/i);
    if (!match || !match[3].trim()) return null;
    const assistant=Array.from(assistantApps.keys()).find(label=>label.toLowerCase()===match[2].toLowerCase());
    return {assistant, prompt:match[3].trim()};
  }
  function toolLabel(name){return String(name||'action').replace(/[_-]+/g,' ');}
  function approvalBox(){
    const action=session?.pending;
    if(!action)return '';
    const billing=['ask_claude','ask_openai'].includes(action.name)?'<p>This sends the prompt below to the selected model and may incur API charges.</p>':'';
    return '<section class="dbx-permit" aria-label="Action approval"><small>Approval needed</small><h3>'+html(toolLabel(action.name))+'</h3>'+billing+'<pre>'+html(JSON.stringify(action.arguments,null,2))+'</pre><div class="dbx-controls">'+btn('Confirm','agent-confirm','primary','data-id="'+html(action.id)+'" '+(agentBusy||needsRefresh?'disabled':''))+btn('Decline','agent-decline','','data-id="'+html(action.id)+'" '+(agentBusy||needsRefresh?'disabled':''))+'</div></section>';
  }
  let reviewingLunch = false;
  function lunchSuggestion(){
    const offer=session?.lunch_offer;
    if(!offer?.id)return '';
    return '<section class="dbx-permit" aria-label="Lunch suggestion"><h3>Lunch suggestion</h3><p>'+
      html(offer.summary)+'</p>'+btn('Review lunch block','lunch-review','','data-id="'+html(offer.id)+'" '+
      (reviewingLunch||agentBusy||needsRefresh||session?.pending?'disabled':''))+'</section>';
  }
  async function reviewLunch(id){
    if(reviewingLunch || agentBusy || needsRefresh || session?.pending || id!==session?.lunch_offer?.id)return;
    reviewingLunch=true;
    redrawChat();
    try {
      const {offer}=await api('alerts/lunch?id='+encodeURIComponent(id));
      if(!inAssistant() || meeting || session?.pending)return;
      if(!offer || offer.id!==id || session?.lunch_offer?.id!==id)throw Error('This lunch suggestion has changed. Refresh Assistant for the latest time.');
      // Mac wall time labels and absolute instants can differ from this phone's time zone.
      const offsetMinutes=Math.round((Date.parse(offer.date+'T'+offer.time+':00Z')-Date.parse(offer.start))/60000);
      if(!Number.isFinite(offsetMinutes) || Math.abs(offsetMinutes)>14*60)throw Error('This lunch time could not be verified.');
      const minutes=Math.abs(offsetMinutes);
      const offset=(offsetMinutes<0?'-':'+')+String(Math.floor(minutes/60)).padStart(2,'0')+':'+String(minutes%60).padStart(2,'0');
      eventForm({title:'Lunch',date:offer.date,time:offer.time,endDate:offer.endDate,endTime:offer.endTime,
        provider:'local',scope:'Personal'},'create',offset);
    }catch(error){notify(error.message);if(inAssistant())await readSession(true);}
    finally{reviewingLunch=false;redrawChat();}
  }
  let meeting=null;
  function openMeeting(event){
    if(event.readOnly){info(event.title,'<p>This occurrence is read-only. Open its calendar to edit it.</p>');return;}
    if(!window.DaybookMeeting.timeRange(event)){eventForm(event);return;}
    stopDictation();
    meeting={event:{...event},text:'',proposal:null,notice:'',submitting:false,uncertain:false};
    nav('assistant');
  }
  function leaveMeeting(){
    stopDictation();
    meeting=null;
    nav('today');
  }
  function meetingView(){
    const {event,proposal,text,notice,submitting,uncertain}=meeting;
    const label=t=>new Date(event.date+'T'+t).toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit'});
    const interval=(a,b)=>label(a)+' – '+label(b);
    const provider=event.provider||'local';
    const guests=provider==='local'?'Only you. No invitations are sent.':
      !Array.isArray(event.invitees)?'Guest list unavailable.':event.invitees.length?event.invitees.join(', '):'No other guests listed.';
    const row=(name,value)=>'<dt>'+name+'</dt><dd>'+html(value)+'</dd>';
    const locked=submitting||uncertain;
    return '<section class="meeting-view"><h1>'+html(proposal?'Move '+event.title+'?':event.title)+'</h1>'+
      '<p class="hint">'+html(new Date(event.date+'T12:00:00').toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric',year:'numeric'}))+'</p>'+
      '<div class="move-card"><dl>'+row(proposal?'From':'Scheduled',interval(event.time,event.endTime))+
      (proposal?row('To',interval(proposal.time,proposal.endTime)):'')+
      row('Calendar',[provider==='local'?'Daybook':provider==='google'?'Google':'iCloud',event.scope].filter(Boolean).join(' · '))+
      row('Guests',guests)+'</dl>'+
      (provider!=='local'?'<p class="hint">Your calendar provider controls guest notifications.</p>':'')+'</div>'+
      (notice?'<p role="status">'+html(notice)+'</p>':'')+
      (proposal?btn(submitting?'Applying move…':'Confirm move','meeting-confirm','move-confirm',locked||dictation||text.trim()?'disabled':''):'')+
      (locked?'':'<form class="dbx-compose" id="dbx-compose"><label class="dbx-field">'+(proposal?'Change the time':'What time should I move this to?')+
      '<textarea name="text" rows="1" required maxlength="200" placeholder="'+(proposal?'Actually, two-thirty':'Move this to two')+'">'+html(text)+'</textarea></label>'+
      '<div class="dbx-sendrow">'+btn(dictation?'Listening…':'Dictate','dictate','','aria-pressed="'+!!dictation+'"')+
      '<button type="submit" class="dbx-btn">Preview move</button></div></form>')+
      '<div class="meeting-tools">'+btn(uncertain?'View approvals':'Back to Today',uncertain?'meeting-status':'meeting-back','',submitting?'disabled':'')+
      (!locked?btn('Edit event details','meeting-edit'):'')+'</div></section>';
  }
  function previewMeeting(text){
    if(!meeting || meeting.submitting || meeting.uncertain)return;
    stopDictation();
    const proposal=window.DaybookMeeting.propose(meeting.event,text);
    meeting.proposal=proposal;
    meeting.text=proposal?'':text;
    meeting.notice=proposal?'':'Try a same-day time such as “2:30 PM”, or choose Edit event details.';
    redrawChat();
  }
  async function confirmMeeting(button){
    const draft=meeting;
    if(!draft?.proposal || draft.submitting || draft.uncertain || dictation || draft.text.trim() || !button.isConnected)return;
    draft.submitting=true;
    const requestId=uid();
    redrawChat();
    try{
      const provider=draft.event.provider||'local';
      if(provider==='local')await db().reloadWorkspace?.();
      const source=provider==='local'?list('events'):db().remoteEvents;
      const latest=source.find(e=>e.id===draft.event.id && (e.provider||'local')===provider);
      if(!window.DaybookMeeting.sameEvent(draft.event,latest)){
        draft.proposal=null;draft.uncertain=true;draft.notice='This event changed. Open it again to review the current details.';
        return;
      }
      const result=await submitCalendar({provider,operation:'update',payload:draft.proposal,preauthorized:true,requestId});
      if(result.status==='cancelled' && result.receipt?.message){
        draft.uncertain=true;draft.proposal=null;draft.notice=result.receipt.message;return;
      }
      if(result.status!=='completed')throw Error();
      reply('Moved '+draft.event.title+' to '+draft.proposal.time+' on '+draft.proposal.date+'.');
      if(meeting===draft)leaveMeeting();
    }catch{
      draft.uncertain=true;draft.notice='Daybook could not verify this move. Check Approvals and your calendar before trying again.';
    }finally{
      draft.submitting=false;
      if(meeting===draft && location.hash==='#assistant'){el().innerHTML=assistant();bind();}
    }
  }
  function assistant() {
    if(meeting)return meetingView();
    const model=agentEnabled(), tools=hasTools();
    const serverMessages=(tools&&session?.messages||[]).filter(m=>['assistant','user'].includes(m.role));
    const transcript=[], slots=Array.from({length:serverMessages.length+1},()=>[]);
    for(const message of history())slots[Math.min(serverMessages.length,Math.max(0,message.afterServerMessages||0))].push(message);
    slots.forEach((local,index)=>{transcript.push(...local);if(serverMessages[index])transcript.push(serverMessages[index]);});
    const locked= tools&&(agentBusy||session?.pending||needsRefresh||session?.status==='busy');
    const details=tools?(agentError || session?.detail || ({uncertain:'Execution needs verification. Check the affected service before taking another action.',model_error:'The local model could not finish this turn.',model_unavailable:'The configured model is unavailable. Check your local model settings.',busy:'The assistant is working on this conversation.'})[session?.status]):'';
    return head('Assistant','Plan your day, capture a task, or prepare an action for approval.')+'<button type="button" class="dbx-btn day-link" data-nav="today">View Today</button>'+
      '<section class="dbx-card dbx-chat">'+(transcript.length?'<div class="dbx-messages" aria-label="Conversation">'+transcript.map(m=>'<div class="dbx-message '+(m.role==='user'?'mine':'')+'"><strong>'+(m.follow_reason?html(m.follow_reason):m.role==='user'?'You':'Daybook')+'</strong><p>'+richText(m.content??m.text)+'</p>'+newsLinks(m)+restaurantSearches(m)+amazonCards(m)+assistantHandoffs(m)+(m.spotify_handoff===true?'<a class="dbx-btn" href="https://open.spotify.com/" target="_blank" rel="noopener noreferrer">Open Spotify</a>':'')+(m.artifacts||[]).filter(a=>Number.isInteger(a.item)).map(a=>'<a class="dbx-btn" download href="/api/agent/artifact?session_id=main&amp;item='+a.item+'">Download '+html(a.filename)+'</a>').join('')+'</div>').join('')+'</div>':
      '<div class="dbx-welcome">'+icon('✳')+'<h2>What’s on your mind?</h2><p>Ask about today or give your assistant something to do.</p></div>')+
      (tools?approvalBox()+lunchSuggestion():'')+follow.render(session?.follow_items||[])+
      (details?'<div class="dbx-status" role="status"><p>'+html(details)+'</p>'+btn('Refresh status','agent-refresh','',agentBusy?'disabled':'')+(['busy','model_error','model_unavailable'].includes(session?.status)&&!needsRefresh?btn('Resume turn','agent-resume','',agentBusy?'disabled':''):'')+'</div>':'')+
      '<div class="dbx-chips">'+[['My day','What is on my schedule today?'],['Add a reminder','Remind me to '],['Plan an event','Schedule ']].map(([label,value])=>btn(label,'example','', 'data-value="'+html(value)+'"')).join('')+btn('Catch me up','catch-up','',tools && (agentBusy||needsRefresh||session?.status==='busy')?'disabled':'')+btn('Check my setup','alert-setup')+'<a class="dbx-btn" href="practice.html">Take a test drive</a>'+(tools?btn('Where were we?','recap'):'')+'</div>'+
      (tools?btn('Choose an action','agent-tool','',locked?'disabled':''):'')+
      '<details class="dbx-permission"><summary>Try asking Daybook</summary><div class="dbx-chips">'+[
        ['Replan my day','My day just changed. Help me fit these priorities before '],
        ['Coordinate agents','Coordinate agents: Claude: Suggest two dinner menus | ChatGPT: Suggest two vegetarian alternatives'],
        ['Debrief a meeting','Debrief my meeting. I promised to '],
        ['Plan a departure','Get me out the door. I need to arrive at '],
        ['Remember a decision','Remember this decision. I chose ']
      ].map(([label,value])=>btn(label,'example','','data-value="'+html(value)+'"')).join('')+'</div></details>'+
      (tools&&!details?btn('Refresh conversation','agent-refresh','',agentBusy?'disabled':''):'')+
      (!model?'<details class="dbx-permission"><summary>More actions</summary><div class="dbx-chips">'+Object.entries(handoffLabels).map(([k,v])=>btn(v,'handoff','','data-kind="'+k+'"')).join('')+'</div><p>To authorize a calendar request immediately, include the exact details. For example, “Schedule lunch on '+addDays(1)+' from 12:00 to 13:00 on my local calendar, go ahead.”</p></details>':'')+
      '<form class="dbx-compose" id="dbx-compose"><label class="dbx-field">Your request<textarea name="text" required maxlength="4000" placeholder="What would you like to get done?">'+html(composerText)+'</textarea></label><div class="dbx-sendrow">'+btn(dictation?'Listening…':'Dictate','dictate','','aria-pressed="'+!!dictation+'"')+'<button type="submit" class="dbx-btn primary" '+(sending||agentBusy||model&&(needsRefresh||session?.status==='busy')?'disabled':'')+'>'+ (sending||agentBusy?'Working…':'Send request')+'</button></div></form></section>';
  }
  async function agentAction(endpoint,payload){
    if(agentBusy || sending)return;
    actionRevision++;
    agentBusy=true;redrawChat();
    try{
      acceptSession(await api('agent/'+endpoint,'POST',{session_id:'main',...payload}));
      if(db().reloadWorkspace)await db().reloadWorkspace();
    }catch(e){
      agentError=e.message+' Refresh the conversation status before submitting another action.';
      needsRefresh=true;
    }finally{agentBusy=false;redrawChat();scheduleBusyRefresh();}
  }
  const isCatchUp = text => /^(?:(?:hey )?jarvis[, ]+)?catch me up(?: since we last spoke)?[.!?]*$/i.test(text.trim());
  const workPhrase = text => text.toLowerCase().trim().replace(/[.!?]+$/, '').replace(/,/g,' ').replace(/\s+/g,' ').replace(/^(?:(?:hey )?jarvis )?(?:please )?/,'');
  const recapQuestion = text => /^(?:where were we|pick up where i left off|what(?: is|'s) waiting on me|what (?:did i finish|have i finished))$/.test(workPhrase(text));
  const planningQuestion = text => /^(?:brief me (?:for|before) my next meeting|get me ready for my next meeting|find (?:me )?[0-9]+ minutes (?:to focus|of focus time)(?: today| tomorrow)?)$/.test(workPhrase(text));
  async function sendAgent(text){
    if(agentBusy||sending)return;
    await readSession();
    if(!inAssistant())return;
    if(session?.pending && !isCatchUp(text) && !recapQuestion(text)){
      composerText=text;redrawChat();notify('Review the pending action first, or ask “Where were we?”');return;
    }
    if(!session || needsRefresh || session.status==='busy'){composerText=text;redrawChat();return;}
    composerText='';
    await agentAction('turn',{text});
  }
  async function chooseTool(){
    let tools;
    try{tools=(await api('agent/tools')).tools;}catch(e){notify(e.message);return;}
    if(!inAssistant()||agentBusy||needsRefresh||session?.pending)return;
    if(!Array.isArray(tools)||!tools.length){notify('No assistant tools are available.');return;}
    const picker=field('Action','<select name="tool">'+tools.map(t=>opt(t.name,toolLabel(t.name))).join('')+'</select>');
    const d=modal('Choose an action',picker+'<p class="dbx-tool-help"></p><div class="dbx-form dbx-tool-inputs"></div><label class="dbx-check"><input name="authorize" type="checkbox"> Authorize this exact action in advance</label><button type="submit" class="dbx-btn primary">Continue</button>',async data=>{
      const def=tools.find(t=>t.name===data.get('tool')), args={};
      for(const [name,spec] of Object.entries(def.parameters?.properties||{})){
        const v=data.get('arg.'+name);
        if(v===null||v==='')continue;
        if(spec.type==='array'||spec.type==='object'){
          try{args[name]=JSON.parse(v);}catch{throw Error('Enter valid JSON for '+toolLabel(name)+'.');}
        }else args[name]=['number','integer'].includes(spec.type)?Number(v):spec.type==='boolean'?v==='true':v;
      }
      if(agentBusy||needsRefresh||session?.pending)throw Error('Check the current conversation before continuing.');
      if(agentEnabled()&&data.has('authorize')&&def.requires_approval){
        const action={name:def.name,arguments:args};
        await agentAction('turn',{text:'Please execute this exact action: '+JSON.stringify(action),preauthorization:action});
      }else await agentAction('manual',{name:def.name,arguments:args});
    });
    const select=d.querySelector('[name=tool]');
    function inputs(){
      const def=tools.find(t=>t.name===select.value);
      d.querySelector('.dbx-tool-help').textContent=def.description||'';d.querySelector('[type=submit]').disabled=def.available===false;
      d.querySelector('[name=authorize]').checked=false;
      d.querySelector('.dbx-check').hidden=!agentEnabled()||!def.requires_approval;
      d.querySelector('.dbx-tool-inputs').innerHTML=Object.entries(def.parameters?.properties||{}).map(([name,spec])=>{
        const req=(def.parameters.required||[]).includes(name)?'required':'', key='arg.'+html(name);
        const values=spec.enum||(spec.type==='boolean'?['true','false']:null);
        const input=values?'<select name="'+key+'" '+req+'><option value="">Choose</option>'+values.map(v=>opt(v,v)).join('')+'</select>':
          spec.type==='array'||spec.type==='object'?'<textarea name="'+key+'" '+req+' placeholder="Enter JSON"></textarea>':(spec.maxLength||0)>1024?'<textarea name="'+key+'" '+req+' maxlength="'+Number(spec.maxLength)+'"></textarea>':inp(key,'',['number','integer'].includes(spec.type)?'number':'text',req);
        return field(html(toolLabel(name))+(req?'':' (optional)'),input);
      }).join('');
    }
    select.onchange=inputs;inputs();
  }
  function stopDictation(){
    const rec=dictation;dictation=null;
    if(rec){rec.onresult=null;rec.onend=null;rec.onerror=null;try{rec.abort();}catch{}}
  }
  window.addEventListener('hashchange',()=>{
    if(location.hash!=='#assistant'){stopDictation();meeting=null;document.body?.classList.remove('meeting-screen');}
  });
  function talk(){
    if(sending||agentBusy){notify('Your assistant is finishing the current request.');return;}
    nav('assistant');
    // Start recognition in the click gesture, including on mobile Safari.
    if(!inAssistant())render('assistant');
    dictate();
  }
  function dictate(){
    const input=el().querySelector('textarea');input.focus();
    if(dictation){dictation.stop();return;}
    const Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
    if(meeting && meeting.proposal){meeting.proposal=null;meeting.notice='';redrawChat();el().querySelector('textarea').focus();}
    if(!Speech){notify('Use the microphone on your keyboard or your computer’s dictation shortcut.');return;}
    const recognizer=new Speech();recognizer.lang=navigator.language;recognizer.interimResults=false;
    recognizer.onresult=e=>{
      if(!inAssistant()||dictation!==recognizer)return;
      const added=Array.from(e.results).slice(e.resultIndex).filter(r=>r.isFinal).map(r=>r[0].transcript).join(' ');
      if(meeting && added.trim()){previewMeeting([meeting.text,added].filter(Boolean).join(' '));return;}
      const active=el().querySelector('textarea');composerText=[active.value.trim(),added.trim()].filter(Boolean).join(' ').slice(0,4000);active.value=composerText;
    };
    recognizer.onerror=()=>notify('Dictation stopped. You can type or use your keyboard microphone.');
    recognizer.onend=()=>{if(dictation===recognizer){dictation=null;redrawChat();}};
    try{
      recognizer.start();dictation=recognizer;
      const button=el().querySelector('[data-x="dictate"]');
      button.textContent='Listening…';button.setAttribute('aria-pressed','true');
    }
    catch{notify('Microphone unavailable. Use keyboard dictation or type your request.');}
  }
  function handoff(kind,text=''){
    if(window.DaybookHandoff?.open){window.DaybookHandoff.open(kind,text);return true;}
    notify('This tool is unavailable in this edition.');return false;
  }
  function addDays(offset) {const d = new Date(day()+'T12:00:00'); d.setDate(d.getDate()+offset);return localDate(d);}
  function localDate(d) {return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');}
  function readDate(text) {
    const iso=text.match(/\b(\d{4}-\d{2}-\d{2})\b/);
    if (iso) return iso[1];
    if (/\btomorrow\b/i.test(text)) return addDays(1);
    const days=['sunday','monday','tuesday','wednesday','thursday','friday','saturday'];
    const weekday=days.findIndex(d=>new RegExp('\\b'+d+'\\b','i').test(text));
    return weekday<0 ? day() : addDays((weekday-new Date(day()+'T12:00:00').getDay()+7)%7 || 7);
  }
  function readTime(text) {
    const m=text.match(/\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b/i)||text.match(/\bat\s+(\d{1,2}):(\d{2})\b/i);
    if(!m) return '';
    let hour=Number(m[1]);
    if ((m[3] && (hour<1||hour>12)) || hour>23 || Number(m[2]||0)>59) return '';
    if(m[3])hour=hour%12+(m[3].toLowerCase()==='pm'?12:0);
    return String(hour).padStart(2,'0')+':'+(m[2]||'00');
  }
  function defersCapture(text) {
    const prefix=/^(?:please\s+)?(?:remind me(?: to)?|remember to|(?:add|create) (?:a |an )?(?:(?:work|personal) )?(?:task|to-do|todo|reminder)(?: to)?|task|todo|to-do)(?:\s*:\s*|\s+)/i.exec(text);
    if(!prefix)return false;
    const request=text.slice(prefix[0].length).trim().replace(/"[^"]*(?:"|$)|“[^”]*(?:”|$)|(?:^|\s)['‘](?!\d).*?['’](?=\s|[.,!?:;]|$)/g,' quoted content ');
    const hold=/(?:\b(?:do not|don['’]t|never)\s+(?:save|add|create|record)|\bwithout\s+(?:saving|adding|creating|recording))(?:\s+((?:this|that|the|a|an) (?:task|reminder)|it|this|that))?(?:\s+(?:just )?yet|\s+for now)?[.!?]*$/i.exec(request);
    if(!hold || hold.index===0)return false;
    const before=request.slice(0,hold.index).trimEnd();
    if(/[,;.!?]$|\b(?:but|and)$/i.test(before))return true;
    if(!hold[1] && !/^without\s/i.test(hold[0]))return false;
    const clause=before.split(/[,;!?]|\.(?=\s|$)|\b(?:but|and)\b/i).pop();
    return !/\b(?:why|whether|how|if)\b|\b(?:to|say|saying|write|writing|words|phrase|called|named)$/i.test(clause);
  }
  function fallback(text) {
    const tests=[['payment',/^(pay|buy|purchase|spend|order)\b/i],['message',/^(send|message|email|text|reply)\b/i],['reservation',/^(reserve|book|make a reservation)\b/i],['calendar',/^(schedule|add an? event|block time|create an? event)\b/i],['reminder',/^remind me(?: to)?\s+/i],['task',/^(?:add (?:a )?(?:task|to-do)|task|to-do|todo|remember to)\s*[: ]\s*/i]];
    const hit=tests.find(([,re])=>re.test(text));
    if(!hit)return {intent:'unknown'};
    const title=text.replace(hit[1],'').replace(/(?:\s+(?:today|tomorrow|on \d{4}-\d{2}-\d{2}|(?:on )?(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday))|\s+at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s*[.!]?$/ig,'').replace(/\s+(?:today|tomorrow)\s*$/i,'').trim()||text;
    return {intent:hit[0],title,date:readDate(text),time:readTime(text)};
  }
  const fitnessGuide='<a class="dbx-btn" href="https://github.com/MateoKeck/Daybook/blob/main/FITNESS.md" target="_blank" rel="noopener noreferrer">Fitness setup</a>';
  async function fitnessBrief(){
    let spoken='Open your Mac-backed Daybook to see your private fitness brief.';
    if(hasTools()){
      try{spoken=(await api('fitness/brief')).spoken;}catch{spoken='The private fitness brief could not be loaded. Check the Mac connection.';}
    }
    info('Private fitness brief','<p>'+html(spoken)+'</p>'+fitnessGuide);
  }
  async function handleRequest(text) {
    if(sending || !text.trim())return;
    stopDictation();
    text=text.trim();pendingText='';
    if(/^(?:take me (?:for|on) a test drive|start (?:the |a )?test drive)$/.test(workPhrase(text))){location.assign('practice.html');return;}
    if(hasTools() && session?.pending && !recapQuestion(text) && !isCatchUp(text)){notify('Review the pending action first, or ask “Where were we?”');return;}
    const dailyRequest=/^(?:(?:hey )?jarvis[, ]+)?(?:my day just changed|replan my day|(?:meeting )?debrief\b|get me out the door|(?:save|remember) (?:this |my |a )?decision\b|show my (?:decisions|nudges)|(?:why|what) did i decide about|(?:show|read) (?:my |the )?debrief for|coordinate agents\s*:|ask my agents\s*:)/i.test(text);
    if(recapQuestion(text)||planningQuestion(text)||dailyRequest){
      if(hasTools()){await sendAgent(text);return;}
      composerText='';
      history().push({role:'user',text,time:new Date().toISOString(),afterServerMessages:0});
      reply('Open Daybook on your Mac’s private address for your own workday, or choose Take a test drive to try a fictional day.');
      render('assistant');return;
    }
    if(/^(?:(?:show|give) me my |show my |my |what(?:[’']s| is) my )?fitness brief[?.!]?$/i.test(text)){
      composerText='';
      await fitnessBrief();return;
    }
    const alertCommand = /^(?:hey jarvis[, ]+|jarvis[, ]+)?(?:catch me up(?: since we last spoke)?|check my setup|(?:please )?send (?:me )?a test alert|stop (?:lunch alerts|calendar catch-up)|if a meeting (?:moves into|takes) my lunch break[, ]+let me know and find another open half hour)[.!?]*$/i.test(text);
    if(alertCommand){
      if(hasTools()){await sendAgent(text);return;}
      composerText='';
      history().push({role:'user',text,time:new Date().toISOString(),afterServerMessages:session?.messages.length||0});
      reply('Open your Mac-backed Daybook to check changes, set up alerts, or teach the lunch rule. Check my setup has the private phone setup guide.');
      render('assistant');return;
    }
    const personalCommand=!/^(?:what(?: is| are) my (?:agenda|schedule|day|tasks|to-dos|fitness brief))\b/i.test(text) && /^(?:(?:please )?remember (?:that )?my |(?:yes, )?remember that preference|i prefer .+ for (?:focus music|workout music|meeting length|writing style|reminder time)|forget my |what (?:do you remember about me|(?:is|are) my )|show my (?:saved preferences|preferences|social drafts|meeting notes)|(?:save|capture|read|show) (?:a |my |the )?(?:meeting note|social draft) )/i.test(text);
    const musicRequest=/^(?:please )?(?:play|put on|find)(?: me)? (.+?)(?: on spotify)?[.!]?$/i.exec(text);
    const musicSearch=!/^(?:please )?find\b/i.test(text) || (/\b(?:music|playlist|songs|beats|spotify)\b/i.test(text) && !/\b(?:notes?|documents?|files?|emails?)\b/i.test(text));
    const music=musicRequest && musicSearch && /\b(?:music|playlist|spotify|jazz|lo-fi|lofi|hip hop|rock|pop|classical|instrumental|songs|beats)\b/i.test(text) && text.length<=200 && !/[\n;]|\b(?:and then|also|then|send|email|schedule|reserve|book|calendar)\b/i.test(text);
    const kitchen=/\b(?:news|headlines|current events|weather)\b/i.test(text) && /^(?:hey jarvis|please |what|catch me up on|brief me on|tell me|give me|read|show me|(?:the |world |us |tech(?:nology)? |business )?(?:news|headlines|weather|current events))/i.test(text);
    if(defersCapture(text)){
      if(hasTools()){await sendAgent(text);return;}
      composerText='';
      history().push({role:'user',text,time:new Date().toISOString(),afterServerMessages:session?.messages.length||0});
      reply('I’ll leave that unsaved.');render('assistant');return;
    }
    if(!hasTools() && kitchen && /\b(?:news|headlines|current events)\b/i.test(text)){
      composerText='';
      history().push({role:'user',text,time:new Date().toISOString(),afterServerMessages:session?.messages.length||0});
      reply('Open your Mac-backed Assistant for a dated spoken briefing. You can read the latest headlines at https://www.theguardian.com/world.');render('assistant');return;
    }
    if(hasTools() && (/^(?:what can my (?:mac(?: mini)?|computer) do|(?:please )?run .+ on my (?:mac(?: mini)?|computer))\b/i.test(text) || kitchen || personalCommand || music || /^(?:(?:show|list)(?: me)? (?:my )?(?:latest |recent )?granola notes|read granola note )/i.test(text))){await sendAgent(text);return;}
    if(!hasTools() && music){
      composerText='';history().push({role:'user',text,time:new Date().toISOString(),afterServerMessages:session?.messages.length||0});
      reply('Say to Siri: “Hey Siri, play '+musicRequest[1].trim()+' on Spotify.”',{spotify_handoff:true});render('assistant');return;
    }
    const addressed=addressedRequest(text);
    const compoundShopping=compoundShoppingRequest(text);
    const shopping=amazonQuery(text);
    const command=text.toLowerCase().replace(/[.!?]+$/, '');
    const homeCommand=(db().status?.home_entities||[]).some(entity=>{
      const label=entity.split('.')[1].replace(/_/g, ' ');
      return [entity, label, 'the '+label].some(target=>command==='check '+target ||
        (entity.startsWith('light.') && ['on','off'].some(state=>
          command==='turn '+state+' '+target || command==='turn '+target+' '+state)));
    });
    const connectedCommand=homeCommand || /^(?:what am i following up on|show my goals|what are my open goals|show my follow-ups)[.?!]?$/i.test(text) || /^(?:own this until (?:it['’]s|it is) done|follow (?:through|up) on|track (?:this|a) goal)\b/i.test(text) || /^ask my agent\s/i.test(text);
    if(agentEnabled() || (hasTools() && (addressed || shopping || compoundShopping || connectedCommand))){await sendAgent(text);return;}
    composerText='';sending=true;
    history().push({role:'user',text,time:new Date().toISOString(),afterServerMessages:session?.messages.length||0});saved();render('assistant');
    try {
      if(!hasTools()){
        const goal=text.match(/^(?:own this until (?:it['’]s|it is) done|follow (?:through|up) on|track (?:this|a) goal)\s*[:,\-]?\s+([\s\S]+)$/i);
        if(goal){
          if(goal[1].trim().length>2000){reply('Please keep the goal under 2,001 characters.');return;}
          list('followDrafts').push({id:crypto.randomUUID(),kind:'goal',instruction:goal[1].trim(),text:''});
          reply('Goal saved on this device. Open your Mac-backed Assistant to run check-ins.');return;
        }
        if(/^(?:what am i following up on|show my goals|what are my open goals|show my follow-ups)[.?!]?$/i.test(text)){
          const drafts=list('followDrafts').map(i=>i.instruction);
          reply(drafts.length?'Saved on this device:\n'+drafts.join('\n'):'You have no follow-up drafts on this device.');return;
        }
      }
      if(compoundShopping && !addressed){reply('Open your Mac-backed Daybook with its local model running to handle this multi-step request.');return;}
      if(shopping){reply('Your search is ready. Choose an item on Amazon to continue.',{amazon_searches:[shopping]});return;}
      if(addressed){reply('Your request is ready. Copy it and send it in '+addressed.assistant+'.',{assistant_handoffs:[addressed]});return;}
      if (/^(?:what(?:’s|'s| is)(?: on)? my (?:schedule|day|agenda)(?: today)?|summari[sz]e my day|show (?:me )?my (?:day|schedule))\s*[?.!]?$/i.test(text)){
        const tasks=list('tasks').filter(t=>!t.done&&t.date<=day()).map(t=>t.title);
        const events=list('events').filter(e=>e.date===day()).map(e=>[e.time,e.title].filter(Boolean).join(' '));
        let providerNotice='';
        if(connected().length) {
          try {const result=await api('events?start='+day()+'&end='+addDays(1));events.push(...result.events.map(e=>[e.allDay?'All day':new Date(e.start).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'}),e.title].join(' ')));if(result.errors?.length)providerNotice=' Some connected calendars could not refresh.';}catch {providerNotice=' Connected calendar events could not refresh.';}
        }
        reply('Today’s calendar: '+(events.join(' · ')||'No events')+'.\nTasks due: '+(tasks.join(' · ')||'None')+'.'+providerNotice);return;
      }
      // Only this fully specified command grants permission directly from chat.
      // Vague or model-inferred approval always opens the event details instead.
      const direct=text.match(/^schedule\s+(.{1,240}?)\s+on\s+(\d{4}-\d{2}-\d{2})\s+from\s+([01]\d|2[0-3]):([0-5]\d)\s+to\s+([01]\d|2[0-3]):([0-5]\d)\s+on\s+(?:my\s+)?(local|google|apple)\s+calendar[,.]?\s+(?:go ahead|execute now|without asking)[.!]?$/i);
      if(direct){
        const [,title,date,sh,sm,eh,em,target]=direct, provider=target.toLowerCase(), time=sh+':'+sm,endTime=eh+':'+em;
        const valid=new Date(date+'T12:00:00');
        if(!Number.isFinite(valid.getTime())||localDate(valid)!==date||endTime<=time){reply('Please give a valid date and an end time later than the start.');return;}
        const result=await submitCalendar({provider,operation:'create',payload:{title,date,time,endTime,endDate:date,scope:provider==='google'?'Work':'Personal'},preauthorized:true});
        reply(result.status==='completed'?'Added “'+title+'” to your '+provider+' calendar on '+date+', '+time+'–'+endTime+'.':'Your calendar provider has not confirmed this change. Check Approvals before retrying.');return;
      }
      const parsed=fallback(text);
      const kind=parsed.intent==='message'?'email':parsed.intent==='reservation'?'reservation':/^(?:open|edit|create|export|write|update)\s+(?:(?:a|the|my)\s+)?(?:text\s+)?file\b/i.test(text)?'file':'';
      if(kind && window.DaybookHandoff?.open){
        reply('You can continue in the '+({email:'email composer',file:'file editor',reservation:'reservation search'})[kind]+'.');
        if(inAssistant())handoff(kind,text);
        return;
      }
      const scope=/\bwork\b/i.test(text)?'Work':'Personal';
      if(['task','reminder'].includes(parsed.intent)) {
        const date=parsed.date||day(), time=parsed.time||'';
        list('tasks').push({id:uid(),title:parsed.title||text,date,scope,done:false,time,kind:parsed.intent});saved();
        reply((parsed.intent==='reminder'?'Reminder':'Task')+' added for '+date+(time?' at '+time:'')+' · '+(parsed.title||text));return;
      }
      if(parsed.intent==='calendar'){
        reply('Check the event details and choose a calendar. You can send it for approval or authorize this exact change now.');
        sending=false;
        if(location.hash!=='#assistant'){reply('Return to Assistant and submit the event request again to open its details.');return;}
        render('assistant');
        const start=parsed.start?new Date(parsed.start):null;
        const time=parsed.time || (start&&!isNaN(start)?start.toTimeString().slice(0,5):'');
        eventForm({title:parsed.title||text,date:parsed.date || (start&&!isNaN(start)?localDate(start):day()),time,scope},'create');return;
      }
      if(['reservation','payment','message'].includes(parsed.intent)){
        queue().push({id:uid(),kind:parsed.intent,title:text,status:'draft',createdAt:new Date().toISOString()});saved();
        reply('Saved your '+parsed.intent+' request in Approvals. It needs a connected execution service before it can be carried out.');return;
      }
      reply('I can capture a task, set a reminder, prepare an event, or summarize today. Try “Remind me to buy groceries tomorrow at 6 pm.”');
    } catch(e) {reply(e.message||'The request could not be completed.');} finally {sending=false;if(location.hash==='#assistant'&&current==='assistant'&&!document.querySelector('.dbx-dialog[open]'))render('assistant');}
  }
  const summary = r => {
    const a=r.action||r.payload||r;
    if(!r.operation&&!a.operation)return '';
    return [a.calendar||r.provider||'local',a.date||a.start,a.time,a.endTime?'to '+a.endTime:a.end?'to '+a.end:'',a.scope].filter(Boolean).join(' · ');
  };
  function reviewDetails(row){
    const details=summary(row);
    const before=row.original&&row.operation==='update'?'Previously: '+[row.original.title,row.original.date,row.original.time,row.original.endTime].filter(Boolean).join(' · '):'';
    const receipt=row.receipt?.message||(row.status==='uncertain'?'Check the provider before submitting another request.':'');
    return [details,before,receipt,row.status==='draft'?'Saved only. An execution service is required.':''].filter(Boolean).map(t=>'<p>'+html(t)+'</p>').join('');
  }
  const titleFor = r => r.action?.title || r.payload?.title || r.title || (r.action?.operation==='delete'?'Remove event':'Calendar change');
  const labels = {create:'Add event',update:'Change event',delete:'Remove event',message:'Message',reservation:'Reservation',payment:'Payment'};
  function approvals(){
    const rows=[...remoteRows.map(r=>({...r,remote:true})),...queue()].sort((a,b)=>(b.createdAt||'').localeCompare(a.createdAt||''));
    const cards=rows.map(r=>{
      const key='data-id="'+html(r.id)+'" data-remote="'+(r.remote?'1':'0')+'"';
      return '<article class="dbx-card dbx-row"><div><small>'+html(labels[r.action?.operation||r.operation||r.kind]||'Action')+' · '+html(r.status)+'</small><h3>'+html(titleFor(r))+'</h3>'+reviewDetails(r)+'</div><div class="dbx-controls">'+(r.status==='pending'?btn('Confirm','confirm','primary',key)+btn('Cancel','cancel','',key):r.status==='draft'?btn('Dismiss','cancel','',key):'')+'</div></article>';
    });
    return head('Approvals','Check the details before your assistant makes a change.')+(hasTools()?'<div class="dbx-card dbx-row"><div><h3>Assistant actions</h3><p>View proposed actions and approve them in the conversation.</p></div>'+btn('Open conversation','open-chat')+'</div>':'')+ (transient?'<p role="status" class="dbx-note">'+html(transient)+'</p>':'')+(cards.join('')||'<div class="dbx-card dbx-empty">'+icon('✓')+'<h2>You’re all caught up</h2><p>Calendar changes and requests that need your attention will appear here.</p></div>');
  }
  function reviewCount(){return [...queue(),...remoteRows].filter(r=>['pending','draft'].includes(r.status)).length;}
  function localApply(row) {
    const events=list('events'), p=row.payload, index=events.findIndex(e=>e.id===p.id);
    if(row.operation==='create'){events.push({...p,id:uid()});}
    else {
      if(index<0)throw Error('This event is no longer available.');
      if(row.original && ['title','date','time','endTime','scope'].some(k=>(events[index][k]||'')!==(row.original[k]||'')))throw Error('This event changed. Cancel this request and review its current details.');
      if(row.operation==='delete')events.splice(index,1);
      else events[index]={...events[index],...p,sample:false};
    }
    row.status='completed';saved();
  }
  async function changeStatus(id,remote,confirm) {
    try {
      if(remote){const updated=await api('actions/'+encodeURIComponent(id)+(confirm?'/confirm':'/cancel'),'POST',{});remoteRows=remoteRows.map(r=>r.id===id?updated:r);if(updated.status==='completed'&&db().refresh)await db().refresh();}
      else {const row=queue().find(r=>r.id===id);if(!row||!['pending','draft'].includes(row.status))return;if(confirm&&row.status==='pending')localApply(row);else row.status='cancelled';saved();}
      notify(confirm?'Approval updated':'Request dismissed');db().render();
    }catch(e){notify(e.message);db().render();}
  }
  function isoOffset(date,time,fixedOffset) {
    if(fixedOffset)return date+'T'+time+':00'+fixedOffset;
    const d = new Date(date+'T'+time+':00'), offset=-d.getTimezoneOffset(), sign=offset>=0?'+':'-';
    return date+'T'+time+':00'+sign+String(Math.floor(Math.abs(offset)/60)).padStart(2,'0')+':'+String(Math.abs(offset)%60).padStart(2,'0');
  }
  async function submitCalendar({provider='local',operation='create',payload,preauthorized=false,requestId,reviewOffset}) {
    let result;
    if(provider==='local'){
      const item={id:uid(),provider,operation,payload:{...payload},status:'pending',createdAt:new Date().toISOString()};
      if(operation!=='create'){const orig=list('events').find(e=>e.id===payload.id);if(!orig)throw Error('This event is no longer available.');item.original={...orig};}
      if(preauthorized===true)localApply(item);
      queue().unshift(item);saved();result=item;
    } else {
      const action={calendar:provider,operation,preauthorized:preauthorized===true,title:payload.title};
      if(requestId)action.requestId=requestId;
      if(operation!=='create'){action.id=payload.id;if(payload.etag)action.etag=payload.etag;}
      if(operation!=='delete'){
        action.allDay=!!payload.allDay;
        action.start=payload.allDay?payload.date:isoOffset(payload.date,payload.time,reviewOffset);
        action.end=payload.allDay?payload.endDate:isoOffset(payload.endDate||payload.date,payload.endTime,reviewOffset);
      }
      result=await api('actions','POST',action);remoteRows=[result,...remoteRows.filter(r=>r.id!==result.id)];
    }
    if(provider!=='local'&&result.status==='completed'&&db().refresh)await db().refresh();
    notify(result.status==='completed'?'Calendar updated':result.status==='pending'?'Calendar change ready for approval':'Check Approvals for the execution status');db().render();return result;
  }
  function modal(title,body,submit) {
    const d=document.createElement('dialog');d.className='dbx-dialog';d.setAttribute('aria-label',title);
    d.innerHTML='<form class="dbx-form"><div class="dbx-row"><h2>'+html(title)+'</h2><button type="button" class="dbx-close" aria-label="Close">×</button></div>'+body+'<p class="dbx-error" role="alert"></p></form>';
    document.body.append(d);d.querySelector('.dbx-close').onclick=()=>d.close();d.onclose=()=>d.remove();
    d.querySelector('form').onsubmit=async e=>{e.preventDefault();const button=e.submitter;button.disabled=true;try{await submit(new FormData(e.target));d.close();}catch(err){d.querySelector('.dbx-error').textContent=err.message;}finally{button.disabled=false;}};d.showModal();return d;
  }
  function eventForm(event={},operation,reviewOffset) {
    event=event||{};operation=operation||(event.id?'update':'create');
    const provider=event.provider||event.calendar||'local', isDelete=operation==='delete', frozen=operation!=='create';
    const remoteStart=event.start?new Date(event.start):null, remoteEnd=event.end?new Date(event.end):null;
    const date=event.date||(event.allDay&&event.start?event.start.slice(0,10):remoteStart?localDate(remoteStart):day());
    const time=event.time||(remoteStart&&!event.allDay?remoteStart.toTimeString().slice(0,5):'09:00');
    const end=event.endTime||(remoteEnd&&!event.allDay?remoteEnd.toTimeString().slice(0,5):time<'23:30'?new Date(date+'T'+time+':00').toTimeString().slice(0,5):'23:59');
    const defaultEnd=!event.endTime&&!remoteEnd&&time<'23:30'?new Date(new Date(date+'T'+time+':00').getTime()+30*60000).toTimeString().slice(0,5):end;
    const options=[{id:'local',name:'Daybook (on this device)'},...connected()];if(!options.some(o=>o.id===provider))options.push({id:provider,name:provider});
    const title=labels[operation];const body=isDelete?'<p>Remove <strong>'+html(event.title)+'</strong> on '+html(date)+' from '+html(provider)+'?</p>':
      (reviewOffset?'<p>Availability checked when you opened this draft. Review the times (UTC'+html(reviewOffset)+') and choose a calendar before submitting.</p>':'')+
      field('Event title',inp('title',event.title,'text','required maxlength="240"'))+field('Calendar','<select name="provider" '+(frozen?'disabled':'')+'>'+options.map(o=>opt(o.id,o.name,o.id===provider)).join('')+'</select>')+
      field('Start date',inp('date',date,'date','required'))+ (event.allDay?field('End date (exclusive)',inp('endDate',event.end?.slice(0,10)||date,'date','required')):'<div class="dbx-fields">'+field('Starts',inp('time',time,'time','required'))+field('Ends',inp('endTime',defaultEnd,'time','required'))+'</div>'+field('End date',inp('endDate',event.endDate||(remoteEnd?localDate(remoteEnd):date),'date','required')))+
      field('Area','<select name="scope">'+opt('Personal','Personal',event.scope!=='Work')+opt('Work','Work',event.scope==='Work')+'</select>');
    const requestId=typeof crypto.randomUUID==='function'?crypto.randomUUID():('request_'+uid());let submitted='';
    const d=modal(title,body+'<label class="dbx-check"><input type="checkbox" name="authorized"> Authorize this exact change now</label><button class="dbx-btn primary" type="submit">Send for approval</button>',async data=>{
      const value=Object.fromEntries(data);const chosen=frozen?provider:value.provider;
      if(!isDelete){
        if(!value.title.trim())throw Error('Enter an event title.');
        if(!event.allDay&&value.endDate===value.date&&value.endTime<=value.time||value.endDate<value.date||event.allDay&&value.endDate<=value.date)throw Error('Choose an end after the start.');
        if(chosen==='local'&&value.endDate!==value.date)throw Error('Local events must start and end on the same day.');
      }
      const payload=isDelete?{id:event.id,title:event.title,date,time,scope:event.scope}:{id:event.id,title:value.title.trim(),date:value.date,time:value.time,endDate:value.endDate,endTime:value.endTime,scope:value.scope,allDay:!!event.allDay};
      if(event.etag)payload.etag=event.etag;
      const signature=JSON.stringify([chosen,operation,payload,value.authorized]);
      if(submitted&&submitted!==signature)throw Error('Close this form and start a new request to change the details.');
      submitted=signature;
      await submitCalendar({provider:chosen,operation,payload,preauthorized:value.authorized==='on',requestId,reviewOffset});
    });
    if(operation==='update'){
      const remove=document.createElement('button');remove.type='button';remove.className='dbx-btn';remove.textContent='Remove event';
      remove.onclick=()=>{d.close();eventForm(event,'delete');};
      d.querySelector('form').append(remove);
    }
    const box=d.querySelector('[name=authorized]');box.onchange=()=>{d.querySelector('[type=submit]').textContent=box.checked?'Apply change now':'Send for approval';};
  }
  function safeLink(value){try{const u=new URL(value);return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.href:'';}catch{return '';}}
  function connections() {
    const fitness=db().status?.fitness;
    const fitnessStatus=fitness ? (fitness.apple_imported?'Apple activity imported. ':'Apple activity not set up. ')+
      (fitness.whoop_token_configured?'WHOOP token configured.':'WHOOP not set up.') : 'On your Mac, connect Apple activity totals or WHOOP recovery.';
    const integrations=[['google','Google Calendar','Work schedule and availability','G'],['apple','Apple Calendar','Personal iCloud calendar','◷']];
    const names=connected().map(c=>c.id);
    const devices=db().status?.home_entities || [], agents=db().status?.registered_agents || [];
    const homeHelp=devices.length ? 'Selected devices: '+devices.join(', ') : 'Choose the lights and sensors Daybook can access from your Mac.';
    const agentHelp=agents.length ? 'Registered: '+agents.join(', ')+'. Try “Ask my agent '+agents[0]+' to …”' : 'Register a personal agent on your Mac to send it a prompt from this conversation.';
    return head('Connections','Manage the calendars, apps, and agents in your workspace.')+'<h2 class="dbx-group">Calendars</h2>'+
      integrations.map(([id,name,help,glyph])=>'<section class="dbx-card dbx-row"><div class="dbx-logo '+id+'">'+glyph+'</div><div class="dbx-fill"><h3>'+name+'</h3><p>'+help+'</p></div>'+btn(names.includes(id)?'Configured':'Set up','setup','','data-provider="'+id+'"')+'</section>').join('')+
      '<h2 class="dbx-group">Assistant model</h2><section class="dbx-card dbx-row"><div class="dbx-logo">✳</div><div class="dbx-fill"><h3>'+html(db().status?.assistant?.enabled?db().status.assistant.model:'Built-in commands')+'</h3><p>'+ (db().status?.assistant?.enabled?'Local Ollama model configured':'Add a local Ollama model for free-form requests.')+'</p></div>'+btn('Setup details','model')+'</section>'+
      '<h2 class="dbx-group">Home and agents</h2><section class="dbx-card dbx-row"><div class="dbx-fill"><h3>Home Assistant</h3><p>'+html(homeHelp)+'</p></div><a class="dbx-btn" href="https://github.com/MateoKeck/Daybook/blob/main/HOME.md" target="_blank" rel="noopener noreferrer">Connect devices</a></section>'+
      '<section class="dbx-card dbx-row"><div class="dbx-fill"><h3>Personal agents</h3><p>'+html(agentHelp)+'</p></div><a class="dbx-btn" href="https://github.com/MateoKeck/Daybook/blob/main/EXTENSIONS.md" target="_blank" rel="noopener noreferrer">Connect an agent</a></section>'+
      '<h2 class="dbx-group">Fitness</h2><div class="dbx-card"><h3>Private fitness brief</h3><p>'+html(fitnessStatus)+'</p><div class="dbx-controls">'+btn('Show fitness brief','fitness-brief')+fitnessGuide+'</div></div>'+
      '<div class="dbx-card"><h3>Strava</h3><p>Prepare a question for your Strava-connected Claude account.</p>'+btn('Prepare Strava question','fitness-strava')+'</div>'+
      '<div class="dbx-card dbx-row"><div class="dbx-fill"><h3>Setup guides</h3><p>Connect email and files, or dictate requests from your wrist.</p></div><a class="dbx-btn" href="https://github.com/MateoKeck/Daybook/blob/main/TOOLS.md" target="_blank" rel="noopener noreferrer">Email &amp; files</a><a class="dbx-btn" href="https://github.com/MateoKeck/Daybook/blob/main/WATCH.md" target="_blank" rel="noopener noreferrer">Apple Watch voice</a></div>'+
      '<h2 class="dbx-group">Music, notes &amp; publishing</h2><div class="dbx-card"><h3>Personal assistant</h3><p>Save preferences, meeting notes and social drafts. Open Spotify or connect Granola and Metricool on your Mac.</p><div class="dbx-controls"><a class="dbx-btn" href="https://open.spotify.com/" target="_blank" rel="noopener noreferrer">Open Spotify</a><a class="dbx-btn" href="https://github.com/MateoKeck/Daybook/blob/main/PERSONAL.md" target="_blank" rel="noopener noreferrer">Setup and voice examples</a><a class="dbx-btn" href="https://github.com/MateoKeck/Daybook/blob/main/MAC.md" target="_blank" rel="noopener noreferrer">Mac Shortcuts setup</a></div></div>'+
      '<div class="dbx-row dbx-group"><h2>Apps & agents</h2>'+btn('Add link','add-agent')+'</div>'+ (list('agents').length?list('agents').map(a=>'<section class="dbx-card dbx-row"><div class="dbx-logo">↗</div><div class="dbx-fill"><h3>'+html(a.name)+'</h3><p>'+html(a.description||safeLink(a.url))+'</p></div><a class="dbx-btn" href="'+html(safeLink(a.url))+'" target="_blank" rel="noopener noreferrer">Open</a>'+btn('Remove','remove-agent','','data-id="'+html(a.id)+'"')+'</section>').join(''):'<div class="dbx-card"><p>Add a shortcut to an agent, fitness tracker, or another app you use.</p></div>');
  }
  function info(title,markup){
    const d=document.createElement('dialog');d.className='dbx-dialog';d.setAttribute('aria-label',title);d.innerHTML='<div class="dbx-form"><div class="dbx-row"><h2>'+html(title)+'</h2><button class="dbx-close" aria-label="Close">×</button></div>'+markup+'</div>';document.body.append(d);d.querySelector('button').onclick=()=>d.close();d.onclose=()=>d.remove();d.showModal();return d;
  }
  function setup(id){
    const google=id==='google';
    info(google?'Set up Google Calendar':'Set up Apple Calendar','<p>Live calendars require Daybook’s local edition on your computer. From the project folder, activate the virtual environment and install the calendar dependencies.</p><code>python -m pip install -r requirements.txt</code>'+
      (google?'<p>Enable Google Calendar API for a Google Cloud project, create a Desktop app OAuth client, and download its JSON credentials. Run the command below, then approve the sign-in in your browser.</p><code>python calendar_api.py connect-google --client ~/Downloads/client_secret.json</code>':
      '<p>Create an app-specific password in your Apple Account. Run the setup command, enter the email and app-specific password at its prompts, then choose your iCloud calendar.</p><code>python calendar_api.py connect-apple</code>')+
      '<p>Reload the local app to see your calendar. Full setup and disconnect instructions are in CALENDARS.md in the source download.</p>');
  }
  function addAgent(){
    modal('Add an app or agent',field('Name',inp('name','','text','required maxlength="80"'))+field('Website',inp('url','','url','required placeholder="https://…"'))+field('Description (optional)',inp('description','','text','maxlength="160"'))+'<button class="dbx-btn primary">Save link</button>',data=>{
      const url=safeLink(data.get('url')), name=data.get('name').trim();if(!name||!url)throw Error('Enter a name and a valid HTTP or HTTPS address.');
      list('agents').push({id:uid(),name,url,description:data.get('description').trim()});saved();render('connections');
    });
  }
  function bind(){
    const pane=el();
    const textarea=pane.querySelector('#dbx-compose textarea');
    if(textarea)textarea.oninput=()=>{
      if(meeting){
        meeting.text=textarea.value;
        if(meeting.proposal){
          meeting.proposal=null;
          redrawChat();
          const input=el().querySelector('textarea');input.focus();input.setSelectionRange(textarea.selectionStart,textarea.selectionEnd);
        }
      }else composerText=textarea.value;
    };
    pane.querySelector('#dbx-compose')?.addEventListener('submit',e=>{e.preventDefault();const text=new FormData(e.target).get('text');if(meeting)previewMeeting(text);else handleRequest(text);});
    pane.querySelectorAll('[data-x]').forEach(b=>b.onclick=()=>{
      const action=b.dataset.x;
      if(action.startsWith('follow-') || action==='share-new'){
        follow.act(action,b.dataset.id,session?.follow_items||[]).catch(e=>notify(e.message));return;
      }
      if(action==='lunch-review'){void reviewLunch(b.dataset.id);return;}
      if(action==='alert-setup'){window.DaybookAlerts.open({api,connected:hasTools,info,html,btn});return;}
      if(action==='recap'){void handleRequest('Where were we?');return;}
      if(action==='catch-up'){void handleRequest('Catch me up since we last spoke');return;}
      if(action==='meeting-confirm')void confirmMeeting(b);
      if(action==='meeting-back' && !meeting?.submitting)leaveMeeting();
      if(action==='meeting-status'){meeting=null;nav('approvals');}
      if(action==='meeting-edit' && meeting && !meeting.submitting){
        const event=meeting.event;leaveMeeting();eventForm(event);
      }
      if(action==='example'){const t=pane.querySelector('textarea');t.value=b.dataset.value;composerText=t.value;t.focus();}
      if(action==='confirm'||action==='cancel'){b.disabled=true;changeStatus(b.dataset.id,b.dataset.remote==='1',action==='confirm');}
      if(action==='dictate')dictate();
      if(action==='copy-assistant-request'){
        const request=b.closest('section').querySelector('.dbx-handoff-text').textContent;
        if(navigator.clipboard?.writeText) navigator.clipboard.writeText(request).then(()=>notify('Request copied.'),()=>notify('Select the request text to copy it.'));
        else notify('Select the request text to copy it.');
      }
      if(action==='open-chat')nav('assistant');
      if(action==='handoff')handoff(b.dataset.kind,composerText);
      if(action==='agent-refresh')readSession(true);
      if(action==='agent-resume'&&!agentBusy&&!needsRefresh)agentAction('resume',{});
      if(action==='agent-tool')chooseTool();
      if(action==='agent-confirm'||action==='agent-decline'){
        if(!needsRefresh&&!agentBusy&&session?.pending?.id===b.dataset.id)agentAction('decide',{approval_id:b.dataset.id,approve:action==='agent-confirm'});
      }
      if(action==='fitness-brief')void fitnessBrief();
      if(action==='fitness-strava')ask('Prepare for Claude: Using my connected Strava account, summarize my recent activities.');
      if(action==='setup')setup(b.dataset.provider);
      if(action==='model')info('Local assistant model',
        '<p>Open Ollama on the Mac that will run Daybook. To install the model used in the setup guide, run this in Terminal.</p>'+
        '<code>ollama pull qwen3:4b-instruct</code>'+
        '<p>From your Daybook folder, start guided setup. It checks tool support, shows which connections are configured, and starts Assistant.</p>'+
        '<code>python3 server.py --setup</code>'+
        '<p>To use that same conversation on iPhone, open the private address from phone setup.</p>'+
        '<div class="dbx-controls"><a class="dbx-btn" href="https://github.com/MateoKeck/Daybook/blob/main/README.md" target="_blank" rel="noopener noreferrer">Mac setup guide</a>'+
        '<a class="dbx-btn" href="https://github.com/MateoKeck/Daybook/blob/main/PHONE.md" target="_blank" rel="noopener noreferrer">Private phone setup</a></div>');
      if(action==='add-agent')addAgent();
      if(action==='remove-agent'){state().agents=list('agents').filter(a=>a.id!==b.dataset.id);saved();render('connections');}
    });
  }
  function ask(text=''){
    if(sending||agentBusy){notify('Your assistant is finishing the current request.');return;}
    pendingText=String(text||'').trim();nav('assistant');
    if(!pendingText)setTimeout(()=>el()?.querySelector('textarea')?.focus(),0);
  }
  function render(view){
    document.body?.classList.toggle('meeting-screen',view==='assistant' && !!meeting);
    const version=++generation;current=view;const pane=el();if(!pane)return;
    if(view==='assistant'){
      const request=pendingText;pendingText='';pane.innerHTML=assistant();
      if(request){handleRequest(request);return;}
      if(!meeting)refreshVisibleConversation();
    }
    if(view==='connections')pane.innerHTML=connections();
    if(view==='approvals'){
      pane.innerHTML=approvals();
      if(db().status?.backend)api('actions').then(r=>{remoteRows=r.actions||[];transient='';}).catch(()=>{transient='Unable to refresh connected-calendar approvals.';}).finally(()=>{
        if(location.hash==='#approvals'&&current===view&&version===generation&&pane.querySelector('.dbx-head')){pane.innerHTML=approvals();bind();}
      });
    }
    bind();
  }
  return {ask,talk,openMeeting,render,eventForm,submitCalendar,reviewCount};
})();

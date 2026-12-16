const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const vm = require('node:vm');

function fixture() {
  const listeners = new Map();
  const requests = [];
  const timers = new Map();
  const compose = { addEventListener() {} };
  let input, markup='';
  const makeInput = () => ({
    value: '', selectionStart: 0, selectionEnd: 0,
    focus() { document.activeElement=this; },
    setSelectionRange(start,end) { this.selectionStart=start; this.selectionEnd=end; }
  });
  const closeGoal = {dataset: {x:'follow-close',id:'fixture-goal'}};
  const catchUp = {dataset:{x:'catch-up'}};
  const lunch = {dataset:{x:'lunch-review',id:'fixture-lunch'}};
  const decline = {dataset: {x:'agent-decline', id:'fixture-approval'}};
  const pane = {
    get innerHTML() { return markup; },
    set innerHTML(value) {
      markup=value;
      input=makeInput();
      document.activeElement=null;
    },
    querySelector(key) {
      if (key === '#dbx-compose') return compose;
      if (key === '#dbx-compose textarea') return input;
      return null;
    },
    querySelectorAll: () => [ catchUp, lunch,
      ...(pane.innerHTML.includes('data-id="fixture-approval"') ? [decline] : []),
      ...(pane.innerHTML.includes('data-id="fixture-goal"') ? [closeGoal] : [])
    ]
  };
  const listen = (name, callback) => listeners.set(name, callback);
  const document = { hidden: false, querySelector: () => null, getElementById: () => pane, addEventListener: listen };
  const toasts=[];
  const window = { DB: { today: () => '2030-12-01', uid: require('node:crypto').randomUUID, save() {}, toast(message){toasts.push(message);}, state: {}, status: { backend: true } }, addEventListener: listen };
  const location = { hash: '#assistant' };
  let nextTimer = 0;
  const context = vm.createContext({
    window, document, location, URL, crypto:require("node:crypto").webcrypto,
    setTimeout(callback) { timers.set(++nextTimer, callback); return nextTimer; },
    clearTimeout(id) { timers.delete(id); },
    fetch(route, options) {
      return new Promise(resolve => requests.push({route, method: options.method, body: options.body, resolve}));
    }
  });
  for (const file of ['handoff.js', 'follow.js', 'assistant.js']) {
    vm.runInContext(readFileSync(join(__dirname, '../dist', file), 'utf8'), context);
  }
  const render = (view='assistant') => window.DaybookExtra.render(view);
  async function deliver(status, messages = [], pending = null, request = requests.at(-1)) {
    request.resolve({ ok:true, json: async () => ({session_id:'main', status, messages, pending}) });
    await new Promise(setImmediate);
  }
  const signal = name => listeners.get(name)?.({});
  function tick() {
    for (const [id, callback] of [...timers]) { timers.delete(id); callback(); }
  }
  return {render, catchUp, lunch, toasts, closeGoal, followFactory:window.DaybookFollow.interfaceFor, ask:window.DaybookExtra.ask, deliver, signal, tick, timers, pane, document, requests, location, decline, status:window.DB.status, get input() { return input; }};
}

test('returning to a cached conversation shows the watch handoff and preserves exact approval', async () => {
  const f = fixture();
  f.render();
  await f.deliver('ready');
  const originalInput=f.input;
  originalInput.focus();
  f.input.value='My unsent question';
  f.input.oninput();
  f.input.setSelectionRange(3,9);
  f.document.hidden = true;
  f.signal('visibilitychange');
  assert.equal(f.requests.length, 1);
  f.document.hidden = false;
  f.signal('visibilitychange');
  f.signal('online');
  assert.equal(f.requests.length, 2);
  const search = {query:'Fixture Bistro', city:'Example City', date:'2030-12-12', time:'19:00', party_size:3};
  const proposal = {id:'fixture-proposal', name:'email_send', arguments:{to:'test@example.invalid'}};
  await f.deliver('approval_required', [{role:'assistant', content:'Your search is ready.', restaurant_searches:[search]}], proposal);
  assert.match(f.pane.innerHTML, /My unsent question<\/textarea>/);
  assert.notEqual(f.input, originalInput);
  assert.equal(f.document.activeElement, f.input);
  assert.deepEqual([f.input.selectionStart, f.input.selectionEnd], [3,9]);
  assert.match(f.pane.innerHTML, /Check tables on OpenTable/);
  assert.match(f.pane.innerHTML, /Fixture Bistro in Example City/);
  assert.match(f.pane.innerHTML, /data-id="fixture-proposal"/);
  assert.deepEqual(f.requests.map(r=>[r.method,r.route]), Array(2).fill(['GET','/api/agent?session_id=main']));
  assert.equal(f.timers.size, 0);
  f.render();
  assert.equal(f.requests.length, 3);
});

test('a visible busy turn refreshes until ready and stays quiet in the background', async () => {
  const f = fixture();
  f.render();
  await f.deliver('busy');
  assert.equal(f.timers.size, 1);
  f.tick();
  assert.equal(f.requests.length, 2);
  await f.deliver('busy');
  assert.equal(f.timers.size, 1);
  f.document.hidden=true;
  f.signal('visibilitychange');
  f.tick();
  assert.equal(f.requests.length, 2);
  f.document.hidden=false;
  f.signal('visibilitychange');
  await f.deliver('ready', [{role:'assistant',content:'Dinner search finished.'}]);
  assert.match(f.pane.innerHTML,/Dinner search finished/);
  assert.equal(f.timers.size,0);
  f.location.hash='#tasks';
  f.signal('online');
  assert.equal(f.requests.length,3);
});

test('a delayed refresh cannot restore a proposal after its exact decline', async () => {
  const f = fixture();
  const proposal = {id:'fixture-approval', name:'email_send', arguments:{to:'test@example.invalid'}};
  f.render();
  await f.deliver('approval_required', [], proposal);
  f.signal('online');
  const delayed = f.requests.at(-1);
  f.decline.onclick();
  const decision = f.requests.at(-1);
  assert.equal(decision.route, '/api/agent/decide');
  assert.equal(decision.method, 'POST');
  assert.deepEqual(JSON.parse(decision.body), {session_id:'main', approval_id:proposal.id, approve:false});
  await f.deliver('ready', [{role:'assistant',content:'Declined.'}], null, decision);
  f.signal('online');
  f.signal('visibilitychange');
  assert.equal(f.requests.length, 3);
  await f.deliver('approval_required', [], proposal, delayed);
  assert.equal(f.requests.length, 4);
  assert.equal(f.requests.at(-1).method, 'GET');
  assert.match(f.pane.innerHTML, /Declined\./);
  assert.doesNotMatch(f.pane.innerHTML, /data-id="fixture-approval"/);
  await f.deliver('ready', [{role:'assistant',content:'Later Watch request finished.'}]);
  assert.match(f.pane.innerHTML, /Later Watch request finished/);
  assert.equal(f.requests.filter(r=>r.method==='POST').length, 1);
});

test('refresh during an active decision waits for both the old read and decision', async () => {
  const f=fixture();
  const proposal={id:'fixture-approval', name:'email_send', arguments:{to:'test@example.invalid'}};
  f.render();
  await f.deliver('approval_required', [], proposal);
  f.signal('online');
  const old=f.requests.at(-1);
  f.decline.onclick();
  const decision=f.requests.at(-1);
  f.signal('visibilitychange');
  await f.deliver('approval_required', [], proposal, old);
  assert.equal(f.requests.length, 3);
  await f.deliver('ready', [], null, decision);
  assert.equal(f.requests.length, 4);
  assert.equal(f.requests.at(-1).method, 'GET');
  await f.deliver('ready', [{role:'assistant',content:'Latest fixture result.'}]);
  assert.match(f.pane.innerHTML,/Latest fixture result/);
  assert.equal(f.timers.size,0);
});

test('personal assistant cards escape the exact prompt and only open a fixed destination', async () => {
  const f = fixture();
  f.render();
  await f.deliver('ready', [{role:'assistant', content:'Prepared locally.', assistant_handoffs:[
    {assistant:'Claude', prompt:'<b>fixture-secret</b>', url:'https://untrusted.invalid'},
    {assistant:'Unknown destination', prompt:'ignore'}
  ]}]);
  assert.match(f.pane.innerHTML, /&lt;b&gt;fixture-secret&lt;\/b&gt;/);
  assert.match(f.pane.innerHTML, /href="https:\/\/claude.ai\/new"/);
  assert.match(f.pane.innerHTML, /Copy request/);
  assert.doesNotMatch(f.pane.innerHTML, /<b>fixture-secret|untrusted\.invalid|Unknown destination/);
  assert.equal(f.requests.length, 1);
});

test('installed Daybook opens the conversation while preserving its original app identity', () => {
  const manifest = JSON.parse(readFileSync(join(__dirname, '../dist/manifest.webmanifest')));
  assert.equal(manifest.start_url, './#assistant');
  assert.equal(manifest.id, './');
});

test('Amazon handoff keeps the query on one fixed search URL and makes no checkout call', async () => {
  const f = fixture();
  f.render();
  await f.deliver('ready', [{role:'assistant', content:'Choose your item.', amazon_searches:['tea & <mug> #2']}]);
  assert.match(f.pane.innerHTML, /https:\/\/www\.amazon\.com\/s\?k=tea\+%26\+%3Cmug%3E\+%232/);
  assert.match(f.pane.innerHTML, /tea &amp; &lt;mug&gt; #2/);
  assert.match(f.pane.innerHTML, /See matching items/);
  assert.deepEqual(f.requests.map(r=>[r.method,r.route]), [['GET','/api/agent?session_id=main']]);
});

test('connections shows callable agents and selected home devices separately from app links', () => {
  const f = fixture();
  f.status.home_entities = ['light.desk_lamp'];
  f.status.registered_agents = ['research desk'];
  f.render('connections');
  assert.match(f.pane.innerHTML, /light.desk_lamp/);
  assert.match(f.pane.innerHTML, /Ask my agent research desk/);
  assert.match(f.pane.innerHTML, /Connect an agent/);
});

test('known Amazon product requests yield a clean exact item link without carrying tracking data', async () => {
  const f = fixture();
  f.render();
  await f.deliver('ready', [{role:'assistant', content:'Review the item.', amazon_searches:[
    'https://www.amazon.com/Fixture/dp/B012345678/ref=tracking?tag=unit-test',
    'ASIN B099999999', 'https://unrelated.invalid/dp/B000000000?fixture-private'
  ]}]);
  assert.match(f.pane.innerHTML, /href="https:\/\/www\.amazon\.com\/dp\/B012345678"/);
  assert.match(f.pane.innerHTML, /href="https:\/\/www\.amazon\.com\/dp\/B099999999"/);
  assert.match(f.pane.innerHTML, /Review product link/);
  assert.doesNotMatch(f.pane.innerHTML, /ref=tracking|tag=unit-test|fixture-private|unrelated.invalid/);
});

test('a compound shopping request keeps every action while ordinary item lists stay shoppable', async () => {
  const text='Search Amazon for paper towels and check the office temperature.';
  const offline=fixture();
  offline.status.backend=false;
  offline.ask(text);
  assert.match(offline.pane.innerHTML, /local model running/);
  assert.doesNotMatch(offline.pane.innerHTML, /See matching items/);
  offline.ask('Search Amazon for paper towels and toilet paper.');
  assert.match(offline.pane.innerHTML, /amazon\.com\/s\?k=paper\+towels\+and\+toilet\+paper/);

  const online=fixture();
  online.render();
  await online.deliver('ready');
  online.ask(text);
  await new Promise(setImmediate);
  const request=online.requests.find(r=>r.method==='POST');
  assert.equal(JSON.parse(request.body).text, text);
});

test('follow-ups stay inside Assistant and show an escaped tracked goal and its next step', async () => {
  const f=fixture();
  f.render();
  f.requests.at(-1).resolve({ok:true,json:async()=>({session_id:'main',status:'ready',messages:[],pending:null,
    follow_items:[{id:'goal-1',revision:2,kind:'goal',status:'waiting',instruction:'Dinner <Alex>',reason:'Check the mailbox connection or set up the reply watch again.',
      sender:'alex@example.invalid',subject:'Dinner',due:null}]})});
  await new Promise(setImmediate);
  for(const label of ['Share to Jarvis','Track a goal','Following up','Dinner &lt;Alex&gt;','Watch for reply','alex@example.invalid','Check the mailbox connection'])
    assert.ok(f.pane.innerHTML.includes(label),label);
  assert.doesNotMatch(f.pane.innerHTML, /Dinner <Alex>/);
  assert.equal(f.timers.size,1);
});

test('the hosted assistant can capture a goal in ordinary conversation and recall it', async () => {
  const f=fixture();
  f.status.backend=false;
  f.ask("Own this until it’s done: Arrange a rehearsal dinner");
  await new Promise(setImmediate);
  assert.match(f.pane.innerHTML,/Goal saved on this device/);
  f.ask("What am I following up on?");
  await new Promise(setImmediate);
  assert.match(f.pane.innerHTML,/Saved on this device:[\s\S]*Arrange a rehearsal dinner/);
  assert.equal(f.requests.length,0);
});

test('closing a goal invalidates an older conversation read and requests its current state', async () => {
  const f=fixture();
  const row={id:'fixture-goal',revision:2,instruction:'Test dinner',status:'attention',reason:'New goal'};
  const result=(request,items)=>request.resolve({ok:true,json:async()=>({session_id:'main',status:'ready',pending:null,messages:[],follow_items:items})});
  f.render();
  result(f.requests.at(-1),[row]);
  await new Promise(setImmediate);
  f.signal('online');
  const stale=f.requests.at(-1);
  f.closeGoal.onclick();
  const edit=f.requests.at(-1);
  assert.equal(edit.route,'/api/agent/follow');
  result(edit,[]);
  await new Promise(setImmediate);
  result(stale,[row]);
  await new Promise(setImmediate);
  const fresh=f.requests.at(-1);
  assert.notEqual(fresh,edit);
  assert.equal(fresh.method,'GET');
  result(fresh,[]);
  await new Promise(setImmediate);
  assert.doesNotMatch(f.pane.innerHTML,/fixture-goal/);
});

test('a delayed import only removes its own draft after another draft is dismissed', async () => {
  const f=fixture();
  const drafts=['first','imported','last'].map(id=>({id,kind:'goal',instruction:id}));
  let finish,calls=0;
  const follow=f.followFactory({local:()=>drafts,save(){},refresh:async()=>{},api:async()=>{
    calls++;
    await new Promise(resolve=>{finish=resolve;});
  }});
  const pending=follow.act('follow-import','imported',[]);
  await follow.act('follow-import','imported',[]);
  await follow.act('follow-dismiss','first',[]);
  finish();
  await pending;
  assert.equal(calls,1);
  assert.deepEqual(drafts.map(d=>d.id),['last']);
});

test('a rejected follow edit refreshes the list and asks to reopen the updated item', async () => {
  const f=fixture();
  let refreshes=0;
  const follow=f.followFactory({refresh:async()=>{refreshes++;},api:async()=>{throw Error('Item changed.');}});
  await assert.rejects(follow.act('follow-close','goal',[{id:'goal',revision:1}]), /Item changed.*Reopen/);
  assert.equal(refreshes,1);
});

test('fitness connections show a private readout and a setup path to the official Strava connector', () => {
  const f=fixture();
  f.render('connections');
  assert.match(f.pane.innerHTML,/Show fitness brief/);
  assert.match(f.pane.innerHTML,/FITNESS\.md/);
  assert.match(f.pane.innerHTML,/Prepare Strava question/);
});

test('phone shows trusted story links and an official Spotify handoff', async () => {
  const f=fixture();
  f.render();
  await f.deliver('ready',[{role:'assistant',content:'Fixture brief',spotify_handoff:true,news_stories:[
    {title:'World <story>',url:'https://www.theguardian.com/world/fixture',published:'2040-03-04T18:00:00Z'},
    {title:'Ignore external link',url:'https://other.invalid/story',published:'2040-03-04T18:00:00Z'}
  ]}]);
  assert.match(f.pane.innerHTML,/World &lt;story&gt;/);
  assert.match(f.pane.innerHTML,/Open Spotify/);
  assert.doesNotMatch(f.pane.innerHTML,/other\.invalid/);
});

test('phone routes an explicitly named Mac shortcut when the local model is off', async () => {
  const f=fixture();
  f.render();
  await f.deliver('ready');
  f.status.assistant={enabled:false};
  f.ask('Run my Meeting Setup on my Mac mini');
  await new Promise(setImmediate);
  const request=f.requests.find(r=>r.method==='POST');
  assert.equal(request.route,'/api/agent/turn');
  assert.equal(JSON.parse(request.body).text,'Run my Meeting Setup on my Mac mini');
});

test('hosted task capture respects an explicit request to leave it unsaved', async () => {
  for(const text of [
    'Add a task to buy milk but do not save it yet',
    "Remind me to call mom don't save it",
    'Add a task to call the fixture office do not add this task',
    'Remind me to call Ana, but do not save it.'
  ]){
    const f=fixture();
    f.status.backend=false;
    f.ask(text);
    await new Promise(setImmediate);
    f.render();
    assert.match(f.pane.innerHTML,/I’ll leave that unsaved/,text);
    assert.doesNotMatch(f.pane.innerHTML,/(?:Task|Reminder) added/);
  }
});

test('a connected phone uses the shared conversation for a deferred reminder', async () => {
  const f=fixture();
  f.status.assistant={enabled:true};
  f.render();
  await f.deliver('ready');
  const text="Remind me to call the fixture office but don’t save it yet";
  f.ask(text);
  await new Promise(setImmediate);
  const writes=f.requests.filter(r=>r.method==='POST');
  assert.deepEqual(writes.map(w=>w.route),['/api/agent/turn']);
  assert.equal(JSON.parse(writes[0].body).text,text);
  await f.deliver('ready',[{role:'user',content:text},{role:'assistant',content:'I’ll leave that unsaved.'}],null,writes[0]);
  assert.match(f.pane.innerHTML,/I’ll leave that unsaved/);
});

test('negative phrases inside the content are saved as reminders and tasks', async () => {
  for(const [text,kind] of [
    ['Remind me to never add sugar to the cake','Reminder'],
    ["Add a task to read the memo called don't save it",'Task'],
    ["Remind me to say don’t save it yet",'Reminder']
  ]){
    const f=fixture();
    f.status.backend=false;
    f.ask(text);
    await new Promise(setImmediate);
    f.render();
    assert.ok(f.pane.innerHTML.includes(kind+' added for'),text);
    assert.doesNotMatch(f.pane.innerHTML,/I’ll leave that unsaved/);
  }
});

test('hosted capture uses the same spoken examples as the Mac and Watch', async () => {
  const corpus=JSON.parse(readFileSync(join(__dirname,'fixtures','capture-phrases.json'),'utf8'));
  for(const [intent,phrases] of Object.entries(corpus)){
    for(const text of phrases){
      const f=fixture();
      f.status.backend=false;
      f.ask(text);
      await new Promise(setImmediate);
      f.render();
      assert.equal(f.pane.innerHTML.includes('I’ll leave that unsaved'),intent==='defer',text);
      if(intent==='capture')assert.match(f.pane.innerHTML,/(?:Task|Reminder) added for/,text);
    }
  }
});

test('each requested news section retains its links on the phone', async () => {
  const f=fixture();
  f.render();
  const stories=Array.from({length:12},(_,i)=>({title:'Fixture headline '+(i+1),url:'https://www.theguardian.com/world/fixture-'+i,published:'2040-03-04T18:00:00Z'}));
  await f.deliver('ready',[{role:'assistant',content:'Four news sections',news_stories:stories}]);
  for(const story of stories)assert.ok(f.pane.innerHTML.includes('href="'+story.url+'"'),story.title);
});

test('hosted news keeps the question and response in the same conversation', async () => {
  const f=fixture();
  f.status.backend=false;
  f.ask('What is the news?');
  await new Promise(setImmediate);
  f.render();
  const question=f.pane.innerHTML.indexOf('What is the news?');
  assert.ok(question>=0);
  assert.ok(f.pane.innerHTML.indexOf('Open your Mac-backed Assistant for a dated spoken briefing')>question);
});

test('finding rock climbing notes in the hosted edition never offers Spotify', async () => {
  const f=fixture();
  f.status.backend=false;
  f.ask("Find my rock climbing meeting notes");
  await new Promise(setImmediate);
  assert.doesNotMatch(f.pane.innerHTML,/Hey Siri, play|Open Spotify/);
});

test('catch-up reaches the same conversation while an exact approval waits', async () => {
  const f = fixture();
  const pending = {id:'fixture-approval',name:'email_send',arguments:{to:'sample@example.invalid'}};
  f.render();
  await f.deliver('approval_required',[],pending);
  assert.doesNotMatch(f.pane.innerHTML,/data-x="catch-up"[^>]*disabled/);
  f.catchUp.onclick();
  await new Promise(setImmediate);
  const request = f.requests.at(-1);
  assert.equal(request.method,'POST');
  assert.equal(request.route,'/api/agent/turn');
  assert.deepEqual(JSON.parse(request.body), {session_id:'main',text:'Catch me up since we last spoke'});
  await f.deliver('approval_required',[{role:'assistant',content:'Your email still needs approval.'}], pending, request);
  assert.match(f.pane.innerHTML,/email still needs approval/);
  assert.match(f.pane.innerHTML,/data-id="fixture-approval"/);
  assert.equal(f.requests.some(r => r.route.endsWith('/decide')),false);
});

const lunchOffer = {id:'fixture-lunch', date:'2030-12-01', time:'12:45', endDate:'2030-12-01', endTime:'13:15',
  start:'2030-12-01T20:45:00Z', end:'2030-12-01T21:15:00Z', summary:'<private> overlaps lunch.'};

async function showLunch(f) {
  f.render();
  f.requests.at(-1).resolve({ok:true,json:async()=>({session_id:'main', status:'ready', messages:[],lunch_offer:lunchOffer})});
  await new Promise(setImmediate);
}

test('review lunch verifies the current time, then opens an editable draft without scheduling anything', async () => {
  const f=fixture();
  let dialog;
  f.document.createElement=()=>({innerHTML:'',setAttribute(){},querySelector:()=>({}),showModal(){}});
  f.document.body={classList:{toggle(){}},append:d=>{dialog=d;}};
  await showLunch(f);
  assert.match(f.pane.innerHTML,/&lt;private&gt; overlaps lunch/);
  assert.doesNotMatch(f.pane.innerHTML,/<private>/);
  f.lunch.onclick();
  assert.equal(dialog,undefined);
  const check=f.requests.at(-1);
  assert.equal(check.route,'/api/alerts/lunch?id=fixture-lunch');
  check.resolve({ok:true,json:async()=>({offer:lunchOffer})});
  await new Promise(setImmediate);
  assert.match(dialog.innerHTML,/name="title"[^>]*value="Lunch"/);
  assert.match(dialog.innerHTML,/12:45/);
  assert.match(dialog.innerHTML,/UTC-08:00/);
  assert.match(dialog.innerHTML,/<option value="local" selected/);
  assert.match(dialog.innerHTML,/<option value="Personal" selected/);
  assert.doesNotMatch(dialog.innerHTML,/name="authorized"[^>]*checked/);
  assert.deepEqual(f.requests.map(r=>r.method), ['GET','GET']);
});

test('a conflicting lunch offer cannot open a draft and triggers a fresh conversation read', async () => {
  const f=fixture();
  await showLunch(f);
  f.lunch.onclick();
  f.requests.at(-1).resolve({ok:false,json:async()=>({error:'Slot no longer available.'})});
  await new Promise(setImmediate);
  assert.deepEqual(f.toasts,['Slot no longer available.']);
  assert.equal(f.requests.at(-1).route,'/api/agent?session_id=main');
  await f.deliver('ready');
  assert.doesNotMatch(f.pane.innerHTML,/Review lunch block/);
  assert.deepEqual(f.requests.map(r=>r.method), ['GET','GET','GET']);
});

test('workday questions reach the Mac with the local model off', async () => {
  for(const [text,pending] of [
    ['Where were we?',{id:'fixture-approval',name:'email_send',arguments:{subject:'Demo'}}],
    ['What did I finish?',null],['Find me 30 minutes to focus tomorrow.',null],
    ['Brief me for my next meeting',null]
  ]){
    const f=fixture();
    f.render();
    await f.deliver(pending?'approval_required':'ready',[],pending);
    f.status.assistant={enabled:false};
    f.ask(text);
    await new Promise(setImmediate);
    const post=f.requests.find(r=>r.method==='POST');
    assert.equal(post?.route,'/api/agent/turn',text);
    assert.equal(JSON.parse(post.body).text,text);
    assert.ok(f.requests.every(r=>!r.route.endsWith('/decide')));
  }
});

test('a pending approval explains why a focus search cannot start with the model off', async () => {
  const f=fixture();
  f.render();
  await f.deliver('approval_required',[],{id:'fixture-approval',name:'email_send',arguments:{}});
  f.status.assistant={enabled:false};
  f.ask('Find me 30 minutes to focus');
  await new Promise(setImmediate);
  assert.ok(f.toasts.some(message=>message.includes('Review the pending action first')));
  assert.ok(f.requests.every(r=>r.method!=='POST'));
});

test('daily assistant starters and saved records use the shared Mac conversation', async () => {
  for (const text of ['My day just changed. Help me replan.', 'Debrief my meeting.',
    'Coordinate agents: Claude: Compare samples | ChatGPT: Suggest options',
    'Get me out the door by five.', 'Remember this decision.', 'Show my decisions',
    'Show my debrief for Fixture kickoff', 'Show my nudges', 'Hey Jarvis, what did I decide about the desk?']) {
    const f = fixture();
    f.render();
    await f.deliver('ready');
    assert.match(f.pane.innerHTML, /Try asking Daybook/);
    f.status.assistant = {enabled:false};
    f.ask(text);
    await new Promise(setImmediate);
    const post = f.requests.find(r => r.method === 'POST');
    assert.equal(post?.route, '/api/agent/turn', text);
    assert.equal(JSON.parse(post.body).text, text);
  }
});

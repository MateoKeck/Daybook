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
    querySelectorAll: () => pane.innerHTML.includes('data-id="fixture-approval"') ? [decline] : []
  };
  const listen = (name, callback) => listeners.set(name, callback);
  const document = { hidden: false, querySelector: () => null, getElementById: () => pane, addEventListener: listen };
  const window = { DB: { today: () => '2030-12-01', save() {}, state: {}, status: { backend: true } }, addEventListener: listen };
  const location = { hash: '#assistant' };
  let nextTimer = 0;
  const context = vm.createContext({
    window, document, location, URL,
    setTimeout(callback) { timers.set(++nextTimer, callback); return nextTimer; },
    clearTimeout(id) { timers.delete(id); },
    fetch(route, options) {
      return new Promise(resolve => requests.push({route, method: options.method, body: options.body, resolve}));
    }
  });
  for (const file of ['handoff.js', 'assistant.js']) {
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
  return {render, ask:window.DaybookExtra.ask, deliver, signal, tick, timers, pane, document, requests, location, decline, status:window.DB.status, get input() { return input; }};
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
  f.ask('Run my Meeting Setup on my Mac mini');
  await new Promise(setImmediate);
  const request=f.requests.find(r=>r.method==='POST');
  assert.equal(JSON.parse(request.body).text,'Run my Meeting Setup on my Mac mini');
});

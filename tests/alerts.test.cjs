const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function fixture() {
  let existing, failSave = false;
  const calls = [];
  const key = Uint8Array.from([1,2,3]);
  const settings = {enabled:true, public_key:'AQID', configured_calendars:{google:true,apple:false}};
  const browser = {isSecureContext:true, PushManager:{}, Notification:{
    permission:'default',
    requestPermission:async () => { calls.push('permission'); return browser.Notification.permission = 'granted'; }
  }};
  const registration = {pushManager:{
    getSubscription:async () => existing,
    subscribe:async options => {
      assert.deepEqual(Array.from(options.applicationServerKey), Array.from(key));
      assert.equal(options.userVisibleOnly, true);
      calls.push('subscribe');
      const endpoint = 'https://push.example.invalid/fixture';
      existing = {endpoint, options, toJSON:() => ({endpoint,keys:{p256dh:'fixture'}}),
        unsubscribe:async () => { calls.push('unsubscribe'); existing = undefined; return true; }};
      return existing;
    }
  }};
  browser.navigator = {serviceWorker:{register:async () => {},ready:Promise.resolve(registration)}};
  const api = async (route, method, value) => {
    calls.push(route);
    if (route === 'alerts/config') return settings;
    assert.equal(method,'POST');
    if (route === 'alerts/subscribe') {
      assert.equal(value.subscription.endpoint, existing.endpoint);
      if (failSave) throw Error('offline');
    } else assert.equal(value.endpoint, existing.endpoint);
    return {message:'Test accepted.'};
  };
  const context = {window:{},atob,Uint8Array};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../dist/alerts.js'),'utf8'),context);
  return {device:() => context.window.DaybookAlerts.device(api,browser), browser, calls, settings,
    fail:flag => {failSave = flag;}, get subscription(){return existing;}};
}

test('setup leaves permission alone, subscribes by gesture, and reconnects a partial save', async () => {
  const f = fixture();
  const first = f.device();
  await first.inspect();
  assert.deepEqual(f.calls,['alerts/config']);
  f.fail(true);
  await assert.rejects(first.connect(),/offline/);
  const retained = f.subscription;
  f.fail(false);
  const reopened = f.device();
  assert.equal((await reopened.inspect()).subscribed,true);
  const receipt = await reopened.test();
  assert.equal(receipt.message,'Test accepted.');
  assert.equal(f.subscription,retained);
  assert.equal(f.calls.filter(c=>c==='subscribe').length,1);
  assert.equal(f.calls.filter(c=>c==='permission').length,1);
  assert.deepEqual(f.calls.slice(-2),['alerts/subscribe','alerts/test']);
  await reopened.disconnect();
  assert.deepEqual(f.calls.slice(-2),['alerts/unsubscribe','unsubscribe']);
  assert.equal(f.subscription,undefined);
});

test('iPhone browser setup requires the installed app, and denied permission cannot register a subscription',async () => {
  const f = fixture();
  f.browser.navigator.userAgent='iPhone';
  const browserTab = await f.device().inspect();
  assert.equal(browserTab.needsHomeScreen,true);
  assert.equal(browserTab.supported,false);
  f.browser.navigator.standalone=true;
  const installed = f.device();
  assert.equal((await installed.inspect()).supported,true);
  f.browser.Notification.requestPermission = async () => 'denied';
  await assert.rejects(installed.connect(),/Allow Daybook/);
  assert.deepEqual(f.calls,['alerts/config','alerts/config']);
});

test('a changed server key asks to reconnect before sending the test',async () => {
  const f=fixture(), device=f.device();
  await device.inspect();
  await device.connect();
  f.settings.public_key='BAUG';
  assert.equal((await device.inspect()).needsReconnect,true);
  await assert.rejects(device.test(), /Enable notifications/);
  assert.equal(f.calls.includes('alerts/test'),false);
});

test('worker displays only generic content and opens the fixed conversation without approving anything',async () => {
  const handlers = {}, notifications = [], opened = [], focused = [];
  const destination='https://daybook.example.invalid/#assistant';
  let windows=[{url:'https://daybook.example.invalid/#approvals',focus:() => focused.push('approval')}];
  const self = {registration:{scope:'https://daybook.example.invalid/',showNotification:(title,options)=>notifications.push({title,...options})},
    clients:{matchAll:async()=>windows,openWindow:async url=>opened.push(url)},
    addEventListener:(name, fn)=>{handlers[name]=fn;}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../dist/alert-worker.js'),'utf8'),{self,URL});
  let completion;
  const run = async (name, extra) => {
    handlers[name]({waitUntil:p=>{completion=p;},...extra});
    await completion;
  };
  await run('push',{data:{json:()=>({title:'private meeting',tag:'private meeting',url:'https://untrusted.invalid/',actions:['approve']})}});
  await run('push',{data:{json:()=>({kind:'test',tag:'daybook-test-42'})}});
  for (let retry=0;retry<2;retry++) {
    await run('push',{data:{json:()=>({tag:'daybook-activity-812'})}});
  }
  assert.equal(notifications[0].tag,undefined);
  assert.equal(notifications[1].tag,'daybook-test-42');
  assert.equal(notifications[2].tag,'daybook-activity-812');
  assert.equal(notifications[3].tag,notifications[2].tag);
  assert.equal(notifications[1].body,'Your test alert reached this device.');
  assert.doesNotMatch(JSON.stringify(notifications),/private meeting|untrusted|approve/);
  const click = {notification:{data:{url:'https://untrusted.invalid/'},close(){}},action:'approve'};
  await run('notificationclick',click);
  assert.deepEqual(opened,[destination]);
  windows.push({url:destination,focus:async()=>focused.push('assistant')});
  await run('notificationclick',click);
  assert.deepEqual(opened,[destination]);
  assert.deepEqual(focused,['assistant']);
});

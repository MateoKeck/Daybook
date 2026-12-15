const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
process.env.TZ = 'America/Los_Angeles';
const context = {window:{}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../dist/meeting.js'),'utf8'),context);
const {propose,requestedTime,sameEvent} = context.window.DaybookMeeting;
const event = {id:'fixture',date:'2030-12-02',time:'10:00',endTime:'10:45',title:'Design sync'};

test('a spoken correction replaces the time and preserves the selected event and duration', () => {
  const draft = propose(event,'move this to two');
  assert.equal(draft.time,'14:00');
  const corrected = propose(event,'Actually, two-thirty.');
  assert.deepEqual([corrected.id,corrected.time,corrected.endTime],['fixture','14:30','15:15']);
  assert.equal(event.time,'10:00');
  for (const [input,time] of [['noon','12:00'],['02:15','02:15'],['two a.m.','02:00'],['2:30 PM','14:30'],['move this meeting to 13:45','13:45'],['move it to two, actually two-thirty','14:30']])
    assert.equal(requestedTime(input),time);
});
test('unsupported or compound requests and unrepresentable calendar ranges cannot become moves', () => {
  for (const request of ['two and email the team','tomorrow at two','after lunch','confirm','email everyone, actually two','2:61','18 PM','twenty','11:30 PM'])
    assert.equal(propose(event,request),null);
  for (const input of [{allDay:true},{readOnly:true},{endDate:'2030-12-03'},{endTime:''}])
    assert.equal(propose({...event,...input},'two'),null);
  assert.equal(propose({...event,date:'2026-03-08'},'2:30 am'),null);
  assert.equal(propose({...event,date:'2026-11-01'},'1:30 am'),null);
});
test('stale snapshots cannot be approved against a different guest list, provider or version', () => {
  assert.ok(sameEvent(event,{...event}));
  for (const field of ['id','provider','title','time','endTime','etag','invitees','readOnly'])
    assert.equal(sameEvent(event,{...event,[field]:'changed'}),false);
});

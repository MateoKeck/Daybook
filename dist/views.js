'use strict';
window.DaybookViews = (() => {
  const $ = (selector) => document.querySelector(selector);
  const db = () => window.DB;
  const dayFormat = (date, options) => new Date(date + 'T12:00:00').toLocaleDateString(undefined, options);
  const isoDay = d => [d.getFullYear(), String(d.getMonth()+1).padStart(2,'0'), String(d.getDate()).padStart(2,'0')].join('-');
  const shift = (date, count) => {
    const d = new Date(date + 'T12:00:00');
    d.setDate(d.getDate() + count);
    return isoDay(d);
  };
  let selectedDay;
  let area = {calendar:'All', tasks:'All'};
  let taskList = 'Open';
  let reminderTimer;
  const option = (value, active) => '<option'+(value === active ? ' selected' : '')+'>'+value+'</option>';
  const empty = text => '<p class="empty">'+text+'</p>';
  const section = (title, count, rows) =>
    '<section class="card"><header class="cardhead"><div class="section-title"><h2>'+title+'</h2></div><span class="sub">'+count+'</span></header><div class="cardbody">'+rows+'</div></section>';
  function titlebar(title, subtitle, action, key) {
    return '<div class="titlebar"><div><h1>'+title+'</h1><p class="date">'+subtitle+'</p></div><button type="button" class="primary" id="viewCreate" data-view-create="'+key+'">'+action+'</button></div>';
  }
  function areaSelect(view) {
    return '<label>Area <select id="viewArea">'+['All','Work','Personal'].map(x=>option(x,area[view])).join('')+'</select></label>';
  }
  function calendar() {
    selectedDay ||= db().today();
    const dow = new Date(selectedDay + 'T12:00:00').getDay();
    const monday = shift(selectedDay, -(dow + 6) % 7);
    let days = '';
    for (let i = 0; i < 7; i++) {
      const date = shift(monday, i);
      days += '<button type="button" data-view-date="'+date+'" aria-label="'+dayFormat(date,{dateStyle:'full'})+'" aria-pressed="'+(date===selectedDay)+'" class="'+(date===selectedDay?'selected':'')+'">'+dayFormat(date,{weekday:'short'})+'<b>'+Number(date.slice(-2))+'</b></button>';
    }
    const events = db().eventsOn(selectedDay).filter(e=>area.calendar==='All'||e.scope === area.calendar);
    return titlebar('Calendar',dayFormat(selectedDay,{month:'long',year:'numeric'}),'Add event','calendar')+
      '<div class="full"><div class="filterbar"><button type="button" class="soft" data-view-date="'+shift(selectedDay,-7)+'" aria-label="Previous week">‹</button><button class="soft" data-view-date="'+db().today()+'">Today</button><button type="button" class="soft" data-view-date="'+shift(selectedDay,7)+'" aria-label="Next week">›</button><input id="viewJump" aria-label="Jump to date" type="date" value="'+selectedDay+'">'+areaSelect('calendar')+'</div><div class="weekday">'+days+'</div>'+
      section(dayFormat(selectedDay,{weekday:'long',month:'short',day:'numeric'}),events.length+' event'+(events.length===1?'':'s'),events.length?db().eventRows(events):empty('No events scheduled for this day.'))+'</div>';
  }
  function tasks() {
    const today = db().today();
    const taskItems = db().state.tasks.filter(t=>(area.tasks==='All'||area.tasks===t.scope)&&(taskList==='All'||(taskList==='Completed')===!!t.done));
    const groups = new Map();
    for(const t of [...taskItems].sort((a,b)=>(a.date||'9999').localeCompare(b.date||'9999')||(a.time||'99').localeCompare(b.time||'99'))) {
      const key = t.date||'';
      if(!groups.has(key)) groups.set(key,[]);
      groups.get(key).push(t);
    }
    return titlebar('Tasks','Your to-dos and reminders.','Add task','tasks')+'<div class="full"><div class="filterbar"><label>Show <select id="viewTaskList">'+['Open','Completed','All'].map(v=>option(v,taskList)).join('')+'</select></label>'+areaSelect('tasks')+'</div><div style="display:grid;gap:16px">'+
      ([...groups].map(([date,items])=>{
        const label = date===today?'Today':date===shift(today,1)?'Tomorrow':date?dayFormat(date,{month:'long',day:'numeric',year:'numeric'}):'No date';
        return section(label,items.length+' item'+(items.length===1?'':'s'),db().taskRows(items));
      }).join('')||section('Tasks','0 items',empty('No tasks match this view.')))+'</div></div>';
  }
  function render(view) {
    $('#content').innerHTML = view==='calendar'?calendar():tasks();
    $('#viewArea').onchange = e=>{area[view]=e.target.value;render(view);};
    $('#viewCreate').onclick = ()=>view==='calendar'?window.DaybookExtra.eventForm({date:selectedDay},'create'):taskForm();
    if(view==='tasks') {
      $('#viewTaskList').onchange = e=>{taskList=e.target.value;render(view);};
      return;
    }
    const go = date=>{
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return;
      selectedDay=date;
      render('calendar');
      Promise.resolve(db().refresh(date)).catch(()=>db().toast('Could not refresh connected calendars.'));
    };
    $('#viewJump').onchange=e=>go(e.target.value);
    $('#content').querySelectorAll('[data-view-date]').forEach(b=>b.onclick=()=>go(b.dataset.viewDate));
  }
  function taskForm(task) {
    const original = task||{};
    const isReminder = original.kind==='reminder';
    const fields='<form id="viewTaskForm"><label>Title<input name="title" maxlength="240" required autofocus value="'+esc(original.title||'')+'"></label>'+
      '<label>Area<select name="scope">'+['Personal','Work'].map(v=>option(v,original.scope||'Personal')).join('')+'</select></label>'+
      '<label>Date<input name="date" type="date" required value="'+esc(original.date||db().today())+'"></label>'+
      '<label>Type<select name="kind"><option value="task">Task</option><option value="reminder"'+(isReminder?' selected':'')+'>Reminder</option></select></label>'+
      '<label>Time<input name="time" type="time" value="'+esc(original.time||'')+'"></label><p class="sub">Timed reminders alert you while Daybook is open.</p>'+
      '<footer><button type="button" class="soft" id="viewCancel">Cancel</button><button type="submit" class="primary">'+(task?'Save changes':'Add item')+'</button></footer></form>';
    db().modal(task?'Edit item':'Add a task',fields);
    const form=$('#viewTaskForm');
    const requiredTime=()=>{form.elements.time.required=form.elements.kind.value==='reminder';};
    requiredTime();
    form.elements.kind.onchange=requiredTime;
    $('#viewCancel').onclick=()=>db().close();
    form.onsubmit=e=>{
      e.preventDefault();
      const item = Object.fromEntries(new FormData(form));
      item.title=item.title.trim();
      if(!item.title) {form.elements.title.focus();return;}
      const saved = task ? db().state.tasks.find(t=>t.id===task.id) : null;
      if(task&&!saved){db().close();db().toast('This task was removed.');return;}
      if(saved) {
        if(saved.date!==item.date||saved.time!==item.time||saved.kind!==item.kind) delete saved.alertedAt;
        Object.assign(saved,item);
      } else db().state.tasks.push({...item,id:db().uid(),done:false});
      db().save(); db().close(); db().render(); db().toast(task?'Changes saved.':'Item added.');
    };
  }
  function checkReminders() {
    const now=new Date(), due=[];
    for(const task of db().state.tasks) {
      if(task.done||task.kind!=='reminder'||!task.time||!task.date||task.alertedAt||task.date!==isoDay(now)) continue;
      const dueAt=new Date(task.date+'T'+task.time);
      if(now >= dueAt) {task.alertedAt=now.toISOString();due.push(task.title);}
    }
    if(!due.length)return;
    db().save();
    const text=due.join(' · ');
    db().toast('Reminder: '+text);
    if ('Notification' in window && Notification.permission==='granted') {
      try {new Notification('Daybook reminder',{body:text});} catch { /* In-app alert is available on mobile. */ }
    }
  }
  function startReminders() {
    if(reminderTimer) return;
    reminderTimer=setInterval(checkReminders,15000);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)checkReminders();});
  }
  return {render,taskForm,startReminders};
})();

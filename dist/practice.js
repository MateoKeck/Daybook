// Standalone fixture. Only the scenario stage and a choice of two times are persisted.
(() => {
  'use strict';
  const key = 'daybook.practice.v1';
  const initial = () => ({stage:'conflict', hour:10});
  const stages = {
    conflict:[10], move:[11,14], email:[11,14], sent:[11,14], kept:[11,14]
  };
  const byId = id => document.getElementById(id);
  function load(){
    try {
      const value = JSON.parse(localStorage.getItem(key));
      if(value && Object.hasOwn(stages,value.stage) && stages[value.stage].includes(value.hour)){
        return {stage:value.stage,hour:value.hour};
      }
    } catch { byId('storage').hidden=false; }
    return initial();
  }
  let state=load();
  const time = hour => hour===14?'2:00 PM':hour===11?'11:00 AM':'10:00 AM';
  const span = hour => hour===14?'2:00–2:30 PM':hour===11?'11:00–11:30 AM':'10:00–10:30 AM';
  function update(stage,hour,notice=''){
    state={stage,hour};
    try { localStorage.setItem(key,JSON.stringify(state)); } catch { byId('storage').hidden=false; }
    show( notice );
  }
  function moved(){ return ['email','sent','kept'].includes(state.stage); }
  function resume(){
    switch(state.stage){
      case 'conflict': return 'Two meetings overlap at 10 AM. Choose a new time for Design review.';
      case 'move': return 'Your proposed move to '+time(state.hour)+' is waiting for review. You can still correct the time.';
      case 'email': return 'You moved Design review. Your email draft to Alex is waiting for review.';
      default: return 'You finished the practice day. You can start over or return to Assistant.';
    }
  }
  function finished(){
    if(!moved())return 'No practice actions completed yet.';
    return 'Moved Design review to '+time(state.hour)+'. '+(state.stage==='sent'?'Sent the practice email to Alex.':state.stage==='kept'?'Kept the draft unsent.':'The email is still a draft.');
  }
  function button(text,fn,primary=false){
    const b=document.createElement('button');
    b.type='button';b.textContent=text;if(primary)b.className='primary';
    b.onclick=fn;byId('choices').append(b);
  }
  function show(notice=''){
    const {stage,hour}=state;
    byId('meeting-time').textContent=span(moved()?hour:10);
    byId('notice').textContent=notice;
    byId('choices').replaceChildren();
    let title,detail;
    if(!moved()){
      title=stage==='conflict'?'Resolve the overlap':'Review the calendar change';
      detail=stage==='conflict'?'Design review and Project kickoff both start at 10 AM. Move Design review to a free half hour.':
        'Design review · Tuesday\nFrom 10:00–10:30 AM to '+span(hour)+'. Alex’s follow-up gets a separate review.';
      if(stage==='move')button('Confirm practice move',()=>update('email',hour,'Calendar move confirmed in practice.'),true);
      for(const target of [11,14]){
        if(stage==='conflict'||hour!==target)button('Move to '+time(target),()=>update('move',target),stage==='conflict'&&target===11);
      }
      if(stage==='move')button('Discard proposal',()=>update('conflict',10));
    }else if(stage==='email'){
      title='Review your follow-up';
      detail='To: Alex Rivera <alex@example.invalid>\nSubject: Design review moved\n\nHi Alex, I moved our Tuesday design review to '+time(hour)+'. See you then!';
      button('Send practice email',()=>update('sent',hour,'Practice email marked sent.'),true);
      button('Keep unsent',()=>update('kept',hour));
    }else{
      title='Practice day complete';detail=finished();
    }
    byId('review-title').textContent=title;byId('details').textContent=detail;
  }
  function ask(raw){
    const text=raw.toLowerCase().trim().replace(/[.,?!]+$/,'').replace(/\s+/g,' ');
    if(['where were we','pick up where i left off'].includes(text))return show(resume());
    if(['what did i finish','what have i finished'].includes(text))return show(finished());
    const match=/^(?:(?:actually[, ]+)?(?:make it|move (?:it|the meeting|design review) to) )?(11(?::00)?(?: ?am)?|2(?::00)?(?: ?pm)?)$/.exec(text);
    if(match&&!moved())return update('move',match[1].startsWith('11')?11:14);
    show(moved()?'Use the review choices or ask “What did I finish?”':'Try “Move it to 11 AM,” then “Actually, make it 2 PM.”');
  }
  byId('ask').onsubmit=event=>{event.preventDefault();ask(byId('request').value);byId('request').value='';};
  byId('questions').onclick=event=>{if(event.target.tagName==='BUTTON')ask(event.target.textContent);};
  byId('restart').onclick=()=>update('conflict',10,'Practice day restarted.');
  window.addEventListener('storage',event=>{if(event.key===key||event.key===null){state=load();show();}});
  show();
})();

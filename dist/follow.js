/* Sharing and follow-through live inside the existing Assistant conversation. */
window.DaybookFollow = (() => {
  function interfaceFor({html, btn, field, inp, modal, info, api, connected, local, save, refresh, toast}) {
    const importing=new Set();
    const button = (label,action,id) => btn(label,action,'','data-id="'+html(id)+'"');
    function render(items=[]) {
      const drafts=local();
      const cards=items.map(item=>{
        const due=item.due ? ' · '+new Date(item.due*1000).toLocaleString() : '';
        const waiting=item.status==='queued'?'Queued':item.status==='attention'?'Ready for review':item.reason?.startsWith('Check the mailbox')?item.reason:item.sender?'Waiting for a reply':'Next check-in';
        return '<article class="dbx-follow-item"><strong>'+html(item.instruction)+'</strong><p>'+html(waiting+due)+'</p>'+
          (item.sender?'<p>'+html('Watching '+item.sender+' for “'+item.subject+'”')+'</p>':'')+
          '<div class="dbx-chips">'+button('View','follow-view',item.id)+button('Continue','follow-continue',item.id)+
          button('Check in','follow-schedule',item.id)+button('Watch for reply','follow-watch',item.id)+button('Finish','follow-close',item.id)+'</div></article>';
      });
      for(const item of drafts){
        cards.push('<article class="dbx-follow-item"><strong>'+html(item.instruction)+'</strong><p>Saved on this device</p>'+
          (item.text?'<p>'+html(item.text.slice(0,240))+'</p>':'')+'<div class="dbx-chips">'+
          button('Copy','follow-copy',item.id)+(connected()?button('Send to Mac','follow-import',item.id):'')+button('Dismiss','follow-dismiss',item.id)+'</div></article>');
      }
      return '<div class="dbx-chips">'+btn('Track a goal','follow-new')+btn('Share to Jarvis','share-new')+'</div>'+
        (cards.length?'<section aria-label="Following up"><h3>Following up</h3>'+cards.join('')+'</section>':'');
    }
    async function base64(file){
      if(file.size>4*1024*1024)throw Error('Choose a file under 4 MiB.');
      return new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onerror=()=>reject(Error('Could not read that file.'));
        reader.onload=()=>resolve(String(reader.result).split(',')[1]);
        reader.readAsDataURL(file);
      });
    }
    function capture(goal) {
      const onMac=connected();
      const key=crypto.randomUUID();
      modal(goal?'Track a goal':'Share to Jarvis',
        field(goal?'What should I follow through on?':'What would you like me to do?',
          '<textarea name="instruction" required maxlength="2000" placeholder="'+(goal?'Get dinner with Alex on the calendar':'Could I make this event?')+'"></textarea>')+
        (goal?'':field('Selected text or link','<textarea name="text" maxlength="12000"></textarea>')+
          (onMac?field('Or choose a screenshot or PDF','<input type="file" name="file" accept="image/png,image/jpeg,application/pdf">'):''))+
        '<p>'+(onMac?(goal?'I’ll start in this conversation and check back in 24 hours. You can change the time.':'Text extraction runs on your Mac. Web links are kept as references.'):'This preview saves a draft on this device. Use the Mac-backed app for check-ins, file reading, and replies.')+'</p>'+
        (!goal?'<p><a href="https://github.com/MateoKeck/Daybook/blob/main/FOLLOW.md#add-share-to-jarvis-to-the-iphone-share-sheet" target="_blank" rel="noopener noreferrer">Install the iPhone share shortcut</a></p>':'')+
        '<button class="dbx-btn primary">'+(onMac?(goal?'Track goal':'Share with Daybook'):'Save draft')+'</button>',async data=>{
          const item={instruction:String(data.get('instruction')||'').trim(),request_id:key};
          if(!item.instruction)throw Error('Add an instruction.');
          if(!goal){
            const text=String(data.get('text')||'').trim(), file=data.get('file');
            if(Boolean(text)===Boolean(file?.size))throw Error('Choose one file or enter one text selection or link.');
            if(text)item.text=text;else item.file_base64=await base64(file);
          }
          if(onMac) await api(goal?'agent/goal':'agent/share','POST',item);
          else {local().push({id:key,kind:goal?'goal':'share',instruction:item.instruction,text:item.text||''});save();}
          await refresh();toast(onMac?'Saved in Assistant':'Draft saved on this device');
        });
    }
    async function act(action,id,items) {
      if(action==='follow-new'||action==='share-new'){capture(action==='follow-new');return;}
      if(['follow-import','follow-dismiss','follow-copy'].includes(action)){
        const drafts=local(), index=drafts.findIndex(i=>i.id===id);
        if(index<0)return;
        const item=drafts[index];
        if(action==='follow-copy'){
          await navigator.clipboard.writeText([item.instruction,item.text].filter(Boolean).join('\n\n'));
          toast('Copied for your Mac-backed Assistant');return;
        }
        if(importing.has(id))return;
        if(action==='follow-import'){
          importing.add(id);
          try{
            await api('agent/'+(item.kind==='goal'?'goal':'share'),'POST',
              {instruction:item.instruction,request_id:item.id,...(item.kind==='share'?{text:item.text}:{})});
          }finally{importing.delete(id);}
        }
        const current=drafts.findIndex(d=>d.id===id);
        if(current>=0)drafts.splice(current,1);
        save();await refresh();return;
      }
      const item=items.find(i=>i.id===id);
      if(!item)return;
      const edit=async(name,values={})=>{
        try {
          await api('agent/follow','POST',{id,revision:item.revision,action:name,...values});
        } catch(error) {
          await refresh();
          throw Error(error.message+' Reopen the current item before retrying.');
        }
        await refresh();
      };
      if(action==='follow-view'){
        const detail=await api('agent/item?id='+encodeURIComponent(id));
        const source=detail.source,reply=detail.reply;
        info('Follow-up details','<p>'+html(detail.instruction)+'</p>'+
          (source?'<h3>'+html(source.kind)+'</h3><pre class="dbx-handoff-text">'+html(source.text)+'</pre>'+
            (source.limited?'<p>Extraction is limited to 12,000 characters and the first eight PDF pages.</p>':''):'')+
          (reply?'<h3>Matching reply</h3><p>'+html(reply.from)+' · '+html(reply.subject)+'</p><pre class="dbx-handoff-text">'+html(reply.body)+'</pre>':'')+
          '<p>'+html(item.reason)+'</p>');return;
      }
      if(action==='follow-schedule'){
        modal('Schedule a check-in',field('Local date and time',inp('when','','datetime-local','required'))+
          '<button class="dbx-btn primary">Save check-in</button>',data=>edit('schedule',{when:new Date(data.get('when')).toISOString()}));return;
      }
      if(action==='follow-watch'){
        modal('Watch for an email reply',field('Sender email',inp('sender','','email','required'))+
          field('Subject contains',inp('subject','','text','required maxlength="180"'))+
          '<p>Checks new mail in your connected inbox for this sender and subject. The next match resumes the goal.</p>'+
          '<button class="dbx-btn primary">Start watching</button>',data=>edit('watch',{sender:data.get('sender'),subject:data.get('subject')}));return;
      }
      if(action==='follow-continue'){
        modal('Continue this item',field('Anything to add?','<textarea name="note" maxlength="2000"></textarea>')+
          '<button class="dbx-btn primary">Continue in Assistant</button>',data=>edit('continue',{note:data.get('note')}));return;
      }
      if(action==='follow-close')await edit('close');
    }
    return {render,act,capture};
  }
  return {interfaceFor};
})();

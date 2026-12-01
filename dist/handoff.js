'use strict';
window.DaybookHandoff = (() => {
  function node(tag, props = {}, text) {
    const el = document.createElement(tag);
    Object.assign(el, props);
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function field(form, label, input) {
    const wrap = node('label', {className:'dbx-field'}, label);
    wrap.append(input);
    form.append(wrap);
    return input;
  }
  function button(text, action, primary = false) {
    const b = node('button', {type:'button',className:'dbx-btn'+(primary?' primary':'')}, text);
    b.onclick = action;
    return b;
  }
  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = node('a', {href:url,download:name});
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(()=>URL.revokeObjectURL(url), 30000);
  }
  function dialog(title) {
    const d = node('dialog',{className:'dbx-dialog'});
    d.setAttribute('aria-label',title);
    const form = node('form',{className:'dbx-form'});
    form.onsubmit = e=>e.preventDefault();
    const top = node('div',{className:'dbx-row'});
    const close = button('×',()=>d.close());
    close.setAttribute('aria-label','Close dialog');
    top.append(node('h2',{},title),close);
    form.append(top);
    const controls = node('div',{className:'dbx-controls'});
    const status = node('p',{className:'sub'});
    status.setAttribute('role','status');
    d.append(form);
    d.onclose=()=>d.remove();
    return {form,controls,status,show(){
      form.append(controls,status);
      document.body.append(d);
      d.showModal();
    }};
  }
  function email(text) {
    const {form,controls,status,show} = dialog('Prepare an email');
    const recipient = field(form,'To',node('input',{type:'email',placeholder:'name@example.com',maxLength:254}));
    const subject = field(form,'Subject',node('input',{type:'text',maxLength:160}));
    const body = field(form,'Message',node('textarea',{rows:6,value:text}));
    const clean = value=>value.replace(/[\r\n]/g,' ');
    controls.append(button('Open email app',()=>{
      if(!form.reportValidity()) return;
      const to=encodeURIComponent(recipient.value.trim()).replace(/%40/gi,'@');
      const params='?subject='+encodeURIComponent(clean(subject.value))+'&body='+encodeURIComponent(body.value);
      window.location.href='mailto:'+to+params;
      status.textContent='Review and send in your email app. You can also download this draft.';
    },true),button('Download .eml',()=>{
      if(!form.reportValidity()) return;
      const message = ['X-Unsent: 1','To: '+clean(recipient.value),'Subject: '+clean(subject.value),'MIME-Version: 1.0','Content-Type: text/plain; charset=UTF-8','Content-Transfer-Encoding: 8bit','',body.value.replace(/\r\n?|\n/g,'\r\n')].join('\r\n');
      download(new Blob([message],{type:'message/rfc822'}),'daybook-draft.eml');
      status.textContent='Draft prepared for download.';
    }));
    show();
  }
  function restaurantSearchUrl({query, city, date, time, party_size}) {
    const url = new URL('https://www.opentable.com/s/');
    const term = [query, city].filter(Boolean).join(' ');
    if(term)url.searchParams.set('term', term);
    if(date && time)url.searchParams.set('dateTime', date + 'T' + time);
    if(party_size)url.searchParams.set('covers', String(party_size));
    return url.href;
  }
  function reservation(text) {
    const {form,controls,status,show} = dialog('Prepare a reservation');
    const venue = field(form,'Restaurant or cuisine',node('input',{required:true,maxLength:160}));
    const city = field(form,'City',node('input',{maxLength:120}));
    const date = field(form,'Date',node('input',{type:'date',required:true}));
    const time = field(form,'Time',node('input',{type:'time',required:true}));
    const party = field(form,'Party size',node('input',{type:'number',value:'2',min:'1',max:'999',step:'1',required:true}));
    const details = field(form,'Request or notes',node('textarea',{rows:3,value:text}));
    const site = field(form,'Booking page (optional)',node('input',{type:'url',placeholder:'https://…'}));
    const summary = ()=>[venue.value,city.value,date.value+' at '+time.value,'Party of '+party.value,details.value].filter(Boolean).join('\n');
    controls.append(button('Copy booking details',async()=>{
      if(!form.reportValidity())return;
      try {
        await navigator.clipboard.writeText(summary());
        status.textContent='Details copied. Complete the booking with the venue.';
      } catch {
        const area=field(form,'Copy these details',node('textarea',{readOnly:true,value:summary(),rows:5}));
        area.focus();area.select();status.textContent='Select and copy these details.';
      }
    },true),button('Open booking service',()=>{
      if(!site.value.trim()){
        if(!party.reportValidity())return;
        const url = restaurantSearchUrl({query:venue.value.trim(),city:city.value.trim(),date:date.value,
          time:time.value,party_size:party.value});
        window.open(url,'_blank','noopener,noreferrer');
        status.textContent='Check the search details on OpenTable and choose a table. You can copy your details here.';
        return;
      }
      let url;
      try {url=new URL(site.value);} catch {site.focus();status.textContent='Enter the venue’s booking URL.';return;}
      if(url.protocol!=='https:'||url.username||url.password){status.textContent='Enter an HTTPS booking page.';site.focus();return;}
      window.open(url.href,'_blank','noopener,noreferrer');
      status.textContent='Use the venue’s page to choose availability and confirm your reservation.';
    }));
    show();
  }
  function fileEditor(text) {
    const {form,controls,status,show}=dialog('Edit a text file');
    const request=field(form,'Editing request',node('textarea',{rows:2,value:text}));
    request.placeholder='Optional notes for this edit';
    const picker=field(form,'Choose a Markdown or text file',node('input',{type:'file',accept:'.md,.txt,text/markdown,text/plain'}));
    const name=field(form,'Download filename',node('input',{value:'note-edited.md',required:true,maxLength:160}));
    const content=field(form,'File contents',node('textarea',{rows:9,spellcheck:true}));
    let selection=0;
    const save=button('Download edited copy',()=>{
      if(!form.reportValidity())return;
      const safe=name.value.trim().replace(/[/\\\x00-\x1f\x7f]/g,'_');
      if(!/\.(txt|md)$/i.test(safe)){status.textContent='Use a .txt or .md filename.';name.focus();return;}
      download(new Blob([content.value],{type:/\.md$/i.test(safe)?'text/markdown;charset=utf-8':'text/plain;charset=utf-8'}),safe);
      status.textContent='Edited copy prepared for download.';
    },true);
    picker.onchange=async()=>{
      const selected=picker.files[0],ticket=++selection;
      if(!selected){save.disabled=false;return;}
      if(!/\.(md|txt)$/i.test(selected.name)||selected.size>2*1024*1024){status.textContent='Choose a .txt or .md file up to 2 MB.';picker.value='';save.disabled=false;return;}
      save.disabled=true;
      try{
        const decoded=new TextDecoder('utf-8',{fatal:true}).decode(await selected.arrayBuffer());
        if(ticket!==selection)return;
        content.value=decoded;name.value=selected.name.replace(/(\.(md|txt))$/i,'-edited$1');
        status.textContent='File opened. Edit its contents below.';
      }catch{if(ticket===selection) status.textContent='Could not read this file as UTF-8 text.';}
      finally{if(ticket===selection)save.disabled=false;}
    };
    controls.append(save);
    show();
  }
  function open(kind, text='') {
    const route={email,message:email,reservation,booking:reservation,file:fileEditor,files:fileEditor};
    const fn=Object.hasOwn(route,kind)?route[kind]:undefined;
    if(!fn)return false;
    fn(String(text??''));
    return true;
  }
  return {open, restaurantSearchUrl};
})();

'use strict';

window.DaybookMeeting = (() => {
  const hours = ['twelve','one','two','three','four','five','six','seven','eight','nine','ten','eleven'];
  const minutes = {fifteen:15, thirty:30, fortyfive:45};
  const clock = date => date.toTimeString().slice(0,5);
  const instant = (day, time) => new Date(day + 'T' + time + ':00');

  // Interpret a complete time utterance. Extra instructions stay unsubmitted.
  function singleTime(request) {
    let text = request.trim().toLowerCase().replace(/[.!?]+$/, '').replace(/-/g, ' ')
      .replace(/^(?:actually[, ]+|instead[, ]+|please\s+)+/, '')
      .replace(/^(?:(?:move|reschedule|shift) (?:this(?: meeting| event)?|it|the meeting) to |make (?:it|that) |at )/, '')
      .replace(/\s+instead$/, '').replace(/\s+/g,' ').trim();
    if (text === 'noon') return '12:00';
    if (text === 'midnight') return '00:00';
    const period = /\s*([ap])\.?m\.?$/.exec(text);
    if (period) text = text.slice(0,period.index).trim();
    const digits = /^(\d{1,2})(?::(\d{2}))?$/.exec(text);
    let hour, minute;
    if (digits) {
      hour = Number(digits[1]);
      minute = Number(digits[2] || 0);
    } else {
      const [word,...rest] = text.split(' ');
      const index = hours.indexOf(word);
      if (index < 0) return null;
      hour = index || 12;
      minute = rest.length ? minutes[rest.join('')] : 0;
    }
    if (hour > 23 || !Number.isInteger(minute) || minute > 59 || (period && (hour < 1 || hour > 12))) return null;
    if (period) hour = hour % 12 + (period[1] === 'p' ? 12 : 0);
    // Bare spoken hours use a daytime reading; the review always shows AM/PM.
    else if (hour >= 1 && hour <= 6 && !(digits && digits[1].startsWith('0'))) hour += 12;
    return String(hour).padStart(2,'0') + ':' + String(minute).padStart(2,'0');
  }

  function requestedTime(request) {
    // A single microphone result can include a self-correction. Every clause
    // must describe a time for this move before the last one can replace it.
    const clauses = request.split(/[, ]+actually[, ]+/i);
    const times = clauses.map(singleTime);
    return times.every(time => time !== null) ? times[times.length-1] : null;
  }

  function timeRange(event) {
    if (event.readOnly || event.allDay || !event.date || !event.time || !event.endTime) return null;
    const start = event.start ? new Date(event.start) : instant(event.date,event.time);
    const end = event.end ? new Date(event.end) : instant(event.endDate || event.date,event.endTime);
    if (!(end > start) || start.toDateString() !== end.toDateString()) return null;
    // The calendar form writes minute precision; don't silently truncate seconds.
    if ([start,end].some(d => d.getSeconds() || d.getMilliseconds())) return null;
    return {start,end};
  }

  function propose(event, request) {
    const range = timeRange(event);
    const time = requestedTime(request);
    if (!range || !time) return null;
    const start = instant(event.date,time);
    const end = new Date(start.getTime() + (range.end - range.start));
    // Ambiguous DST times cannot round trip through the calendar form's wall clock.
    const repeated = d => [-1,1].some(direction => {
      const otherDay = new Date(d);
      otherDay.setDate(d.getDate()+direction);
      const shift = otherDay.getTimezoneOffset()-d.getTimezoneOffset();
      const other = new Date(d.getTime()+shift*60000);
      return shift!==0 && other.toDateString()===d.toDateString() && clock(other)===clock(d);
    });
    if (clock(start) !== time || end.toDateString() !== start.toDateString() ||
        repeated(start) || repeated(end) || instant(event.date,clock(end)).getTime() !== end.getTime()) return null;
    return {id:event.id,title:event.title,date:event.date,time,endDate:event.date,endTime:clock(end),
      scope:event.scope,allDay:false,etag:event.etag};
  }

  function sameEvent(original, latest) {
    return !!latest && ['id','provider','title','date','time','endTime','endDate','scope','etag','readOnly','allDay','start','end']
      .every(key => original[key] === latest[key]) &&
      JSON.stringify(original.invitees) === JSON.stringify(latest.invitees);
  }
  return {requestedTime,timeRange,propose,sameEvent};
})();

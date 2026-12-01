'use strict';

window.DaybookServices = (() => {
  const pendingKey = 'daybook.workspace.pending.v1';
  const stampKey = 'daybook.workspace.version.v1';
  const endpoint = '/api/workspace';
  let version = 0;
  let mode = 'loading';
  let dirty = false;
  let writing = false;
  let weatherRequest = 0;

  function read(key) {
    try { return JSON.parse(localStorage.getItem(key)); } catch { return null; }
  }

  function write(key, value) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch { return false; }
  }

  function syncMode(db, nextMode) {
    mode = nextMode;
    db.syncMode = nextMode;
  }

  function restore(db, state) {
    Object.assign(db.state, state);
    db.render();
  }

  function snapshot(db) {
    return JSON.parse(JSON.stringify(db.state));
  }

  function conflict(db) {
    const saved = write('daybook.workspace.conflict.' + Date.now(), snapshot(db));
    syncMode(db, 'conflict');
    if (saved) write(pendingKey, null);
    db.toast(saved
      ? 'Another edit reached the server first. Your copy is backed up in this browser. Reload to open the server version.'
      : 'Sync paused after conflicting edits. Keep this tab open to preserve your changes.');
  }

  async function request(method, body) {
    const response = await fetch(endpoint, {
      method, cache: 'no-store',
      headers: body ? {'Content-Type': 'application/json'} : {},
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(10000)
    });
    if (!response.ok) {
      const error = new Error('Workspace request failed');
      error.status = response.status;
      throw error;
    }
    const result = await response.json();
    if (!Number.isInteger(result.version) || result.version < 0) throw new Error('Invalid workspace response');
    return result;
  }

  async function flush(db) {
    if (writing || mode !== 'local') return;
    writing = true;
    try {
      while (dirty) {
        dirty = false;
        const current = snapshot(db);
        const result = await request('PUT', {version, state: current});
        version = result.version;
        write(stampKey, version);
        write(pendingKey, dirty ? {version, state: snapshot(db)} : null);
      }
    } catch (error) {
      dirty = true;
      if (error.status === 409) conflict(db);
      else {
        syncMode(db, 'offline');
        db.toast('Server sync paused. Your edits are in this browser. Reload to retry.');
      }
    } finally { writing = false; }
  }

  function save(db) {
    if (mode === 'browser') return;
    if (mode === 'conflict') {
      write('daybook.workspace.conflict.latest', snapshot(db));
      return;
    }
    dirty = true;
    write(pendingKey, {version: mode === 'loading' ? read(stampKey) || 0 : version, state: snapshot(db)});
    void flush(db);
  }

  async function init(db) {
    void weather(db);
    try {
      const remote = await request('GET');
      const previous = read(pendingKey);
      version = remote.version;
      syncMode(db, 'local');
      if (previous && previous.state) {
        if (!dirty) restore(db, previous.state);
        if (previous.version !== version) {
          // The server may have committed the last write before the browser lost its response.
          if (JSON.stringify(remote.state) !== JSON.stringify(previous.state)) {
            conflict(db);
            return;
          }
          write(pendingKey, null);
          dirty = false;
        } else dirty = true;
      } else if (remote.state && typeof remote.state === 'object') {
        restore(db, remote.state);
      }
      write(stampKey, version);
      if (dirty) await flush(db);
    } catch {
      const knownVersion = read(stampKey);
      version = Number.isInteger(knownVersion) ? knownVersion : 0;
      syncMode(db, knownVersion !== null ? 'offline' : 'browser');
    }
  }

  function condition(code) {
    if (code === 0) return 'Clear skies';
    if (code === 1) return 'Mostly clear';
    if (code === 2) return 'Partly cloudy';
    if (code === 3) return 'Overcast';
    if ([45,48].includes(code)) return 'Fog';
    if ([51,53,55,56,57].includes(code)) return 'Drizzle';
    if ([61,63,65,66,67].includes(code)) return 'Rain';
    if ([71,73,75,77,85,86].includes(code)) return 'Snow';
    if ([80,81,82].includes(code)) return 'Rain showers';
    if ([95,96,99].includes(code)) return 'Thunderstorms';
    return 'Forecast available';
  }

  async function weather(db, useLocation = false) {
    const requestId = ++weatherRequest;
    let latitude = 37.775, longitude = -122.419;
    let label = 'San Francisco';
    if (useLocation) {
      try {
        const pos = await new Promise((resolve, reject) =>
          navigator.geolocation.getCurrentPosition(resolve, reject, {timeout: 10000, maximumAge: 900000}));
        latitude = +pos.coords.latitude.toFixed(2);
        longitude = +pos.coords.longitude.toFixed(2);
        label = 'Your location';
      } catch {
        if (requestId === weatherRequest) db.toast('Location unavailable. Showing San Francisco weather.');
      }
    }
    if (requestId !== weatherRequest) return;
    const key = 'daybook.forecast.' + latitude + ',' + longitude;
    const cached = read(key);
    const display = data => {
      if (requestId !== weatherRequest) return;
      db.weatherInfo = data;
      db.updateWeather?.();
    };
    if (cached && Date.now() - cached.updated < 900000) {
      display(cached);
      return;
    }
    const parameters = new URLSearchParams({
      latitude, longitude, current:'temperature_2m,weather_code',
      daily:'temperature_2m_max,temperature_2m_min',
      temperature_unit:'fahrenheit', timezone:'auto', forecast_days:'1'
    });
    try {
      const r = await fetch('https://api.open-meteo.com/v1/forecast?' + parameters, {signal: AbortSignal.timeout(9000)});
      if (!r.ok) throw new Error();
      const {current,daily} = await r.json();
      const values = [current.temperature_2m, daily.temperature_2m_max[0], daily.temperature_2m_min[0]];
      if (!values.every(Number.isFinite)) throw new Error();
      const [temp, high, low] = values.map(Math.round);
      const info = {label,temp,high,low,condition:condition(current.weather_code),ready:true,updated:Date.now()};
      display(info);
      write(key, info);
    } catch {
      display({label, temp:null, high:null, low:null, condition:'Forecast unavailable', ready:false});
    }
  }

  async function reloadWorkspace(db) {
    if (mode !== 'local' || dirty || writing) return;
    const observed = version;
    try {
      const remote = await request('GET');
      if (dirty || writing || observed !== version || mode !== 'local' || !remote.state || remote.version <= version) return;
      version = remote.version;
      write(stampKey, version);
      restore(db, remote.state);
    } catch { /* A later refresh or normal sync can retry. */ }
  }
  return {init, save, weather, reloadWorkspace};
})();
